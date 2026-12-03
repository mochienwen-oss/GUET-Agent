# indexing.py —— 向量库：Qdrant 连接 + bge embedding + 文档入库/删除/重建/分块/预览
# 章节、条款和已审核的表格行都保留原文位置。
# 检索、精排与证据门在 retrieval.py。
import os
import re
import hashlib
from typing import TYPE_CHECKING
from documents.catalog.document_availability import writer_lock, mutation
from documents.catalog.table_chunks import TABLE_PROOF_FIELDS, table_index_proof

from qdrant_client import QdrantClient, models

from core.config import settings
from agent.core import citations

if TYPE_CHECKING:
    from sentence_transformers import SentenceTransformer

_client: QdrantClient | None = None
_encoder: "SentenceTransformer | None" = None


def _get_client() -> QdrantClient:
    global _client
    if _client is None:
        if settings.vector_backend == 'pgvector':
            from database.db import engine
            from agent.tools.search_regulations.scripts.index_ops.postgres_index import PostgresIndex
            _client = PostgresIndex(engine)
        elif settings.vector_backend == 'qdrant':
            _client = (QdrantClient(path=settings.qdrant_path, force_disable_check_same_thread=True) if settings.qdrant_path
                       else QdrantClient(url=settings.qdrant_url))
        else:
            raise ValueError('未知的向量存储配置')
    return _client


def _device_kwargs() -> dict:
    """embedding 的 device 参数：`auto` 交给 ST 自选，否则显式指定（默认 cpu）。

    见 config.embed_device 的注释：线上是为了不和 vLLM 抢显存，
    本地是因为 dense + sparse 两份 bge-m3 会把 15G 内存吃满并卡死。
    """
    if settings.embed_device == "auto":
        return {}
    return {"device": settings.embed_device}


def _get_encoder() -> "SentenceTransformer":
    global _encoder
    if _encoder is None:
        import torch
        from sentence_transformers import SentenceTransformer

        torch.set_num_threads(settings.inference_threads)
        _encoder = SentenceTransformer(settings.embed_model, **_device_kwargs())
    return _encoder


def _encode_sparse(texts: list[str]) -> list:
    """Use the current BM25 vocabulary if present; first publish creates it."""
    from agent.tools.search_regulations.scripts.index_ops import bm25

    vocab = bm25.load_vocab()
    if vocab is None:
        return [None] * len(texts)
    out = []
    for text in texts:
        indices, values = bm25.doc_vector(text, vocab)
        out.append(models.SparseVector(indices=indices, values=values) if indices else None)
    return out


def build_bm25_vocab(roots: list[str]) -> int:
    """从 md 目录/文件建 BM25 词表并落盘，返回词表大小。

    在**全量入库之前**跑一次。词表是语料级统计量（df/idf/avgdl），必须覆盖所有
    将要入库的块，否则查询侧分词出来的词找不到 id。

    统计单位是正文块，与入库使用同一条切分路径。
    """
    from agent.tools.search_regulations.scripts.index_ops import bm25

    chunk_texts: list[str] = []
    for r in roots:
        paths: list[str] = []
        if os.path.isdir(r):
            for dp, _d, ns in os.walk(r):
                paths.extend(os.path.join(dp, n) for n in sorted(ns)
                             if n.lower().endswith(".md"))
        elif os.path.isfile(r):
            paths.append(r)
        for p in paths:
            with open(p, encoding="utf-8", errors="ignore") as f:
                text = f.read()
            chunk_texts.extend(u["text"] for u in _build_index_units(text))
    vocab = bm25.build_vocab(chunk_texts)
    bm25.save_vocab(vocab)
    return len(vocab["terms"])


def ensure_collection() -> None:
    """确保 collection 存在（**命名向量**：dense 1024 维余弦 + sparse 词权重）。

    ★ 命名向量而不是单一匿名向量：混合召回要在同一个 collection 里放两种向量，
      Qdrant 的 prefetch/融合都要求按名字取（`using="dense"` / `using="sparse"`）。
    ⚠️ 从旧版（匿名单向量）升级过来必须**重建 collection**：
       旧点没有 dense/sparse 命名向量，混在一起检索会直接报错。
       本地：`rm -rf qdrant_local`；线上：删掉 collection 后全量重建索引。
    """
    client = _get_client()
    if client.collection_exists(settings.qdrant_collection):
        return
    enc = _get_encoder()
    dim = enc.get_sentence_embedding_dimension() or 1024
    client.create_collection(
        collection_name=settings.qdrant_collection,
        vectors_config={"dense": models.VectorParams(size=dim,
                                                     distance=models.Distance.COSINE)},
        sparse_vectors_config={"sparse": models.SparseVectorParams()},
    )


def _is_meaningless(text: str) -> bool:
    return not re.sub(r"[\s#|:—\-]+", "", text)


def _is_complete_article(text: str) -> bool:
    return bool(re.match(r"\s*(?:#{1,6}\s*)?第[一二三四五六七八九十百零〇]+条", text))


def _build_index_units(text: str, category: str = "",
                       document_id: int | None = None) -> list[dict]:
    """The single upload, reindex, preview and batch chunking implementation."""
    from documents.catalog.document_chunks import build_chunks
    return build_chunks(text, category, document_id=document_id)


def _evidence_type_filter():
    return models.FieldCondition(key="block_type", match=models.MatchAny(any=["paragraph", "table"]))


def _is_indexed_evidence(payload: dict) -> bool:
    block_type = payload.get("block_type")
    if block_type == "paragraph":
        return True
    if block_type != "table":
        return False
    return any(isinstance(payload.get(field), str) and re.fullmatch(r"[0-9a-f]{64}", payload[field])
               for field in TABLE_PROOF_FIELDS)


def _approved_index_units(text: str, units: list[dict], document_id: int, *,
                          review_policy: dict[str, str] | None = None,
                          auto_quality: bool = False) -> list[dict]:
    from documents.review.rulings_store import chunk_decisions, chunk_review_sha

    decisions = chunk_decisions()
    source_sha = hashlib.sha256(text.encode("utf-8")).hexdigest()
    accepted = []
    for unit in units:
        kind = unit.get("block_type")
        if kind not in ("paragraph", "table"):
            continue
        if kind == "table" and (unit.get("source_sha256") != source_sha or unit.get("review_flags")):
            continue
        review_sha = chunk_review_sha(unit)
        action = decisions.get(review_sha, {}).get("action")
        if action is None and kind == "paragraph" and review_policy:
            original_sha = review_policy.get(unit.get("chunk_id"))
            action = decisions.get(original_sha, {}).get("action")
        if action == "reject" or (review_policy is not None and action != "verify"):
            continue
        if kind == "table":
            proof = table_index_proof(unit, action, review_sha, auto_quality=auto_quality)
            if proof is None:
                continue
            unit = dict(unit, **{proof[0]: proof[1]})
        elif auto_quality and unit.get("review_flags") and action != "verify":
            continue
        accepted.append(dict(unit, document_id=document_id))
    return accepted


def _delete_vectors(client: QdrantClient, document_id: int) -> None:
    """删除某文档在 Qdrant 中的全部向量（按 payload.document_id 过滤）。"""
    client.delete(
        collection_name=settings.qdrant_collection,
        points_selector=models.FilterSelector(
            filter=models.Filter(
                must=[models.FieldCondition(
                    key="document_id", match=models.MatchValue(value=document_id)
                )]
            )
        ),
        wait=True,
    )


def _index_text(title: str, heading_path: list[str], text: str) -> str:
    heading = " / ".join(citations.clean_path(heading_path, title))
    return f"《{title}》\n" + (heading + "\n" if heading else "") + text


def _refresh_sparse():
    """Recompute the shared sparse feature space during closed maintenance.

    Dense vectors are untouched. Never publish a new vocabulary while some
    points still use the previous term IDs/weights.
    """
    if not settings.use_sparse:
        return
    from agent.tools.search_regulations.scripts.index_ops import bm25
    client = _get_client()
    rows, offset = [], None
    while True:
        records, offset = client.scroll(collection_name=settings.qdrant_collection,
                                         scroll_filter=models.Filter(must=[_evidence_type_filter()]),
                                         limit=512, offset=offset,
                                         with_payload=True, with_vectors=False)
        rows.extend(row for row in records if _is_indexed_evidence(row.payload or {}))
        if offset is None:
            break
    if not rows:
        return  # 删空了集合：无块可统计，保留旧词表，下次入库自然重建
    texts = []
    for row in rows:
        payload = row.payload or {}
        texts.append(_index_text(payload.get("source") or "", payload.get("heading_path") or [], payload["text"]))
    vocab = bm25.build_vocab(texts)
    batch_size = max(1, settings.index_upsert_batch_size)
    for start in range(0, len(rows), batch_size):
        updates = []
        for row, text in zip(rows[start:start + batch_size], texts[start:start + batch_size]):
            indices, values = bm25.doc_vector(text, vocab)
            updates.append(models.PointVectors(id=row.id, vector={
                "sparse": models.SparseVector(indices=indices, values=values)}))
        client.update_vectors(collection_name=settings.qdrant_collection,
                              points=updates, wait=True)
    # Publish last, atomically. A failure leaves the maintenance marker closed.
    bm25.save_vocab(vocab)


def _index_document(document_id: int, title: str, text: str, category: str = "",
                    *, units: list[dict] | None = None,
                    review_policy: dict[str, str] | None = None,
                    auto_quality: bool = False) -> int:
    """Structure evidence -> named dense/sparse vectors; source stays in PostgreSQL.

    Uploads and reindexing use the same structural splitter. Explicit batches
    are checked against the same rulings. Encoding checks precede deletion.
    """
    ensure_collection()
    client = _get_client()
    encoder = _get_encoder()
    if units is None:
        units = _build_index_units(text, category=category, document_id=document_id)
    units = _approved_index_units(text, units, document_id, review_policy=review_policy,
                                  auto_quality=auto_quality)
    if not units:
        raise ValueError("没有可入库的完整结构块，未修改原索引")

    embed_inputs = [_index_text(title, unit["heading_path"], unit["text"]) for unit in units]
    # Complete units are never silently truncated by the embedding tokenizer.
    limit = encoder.max_seq_length
    for value in embed_inputs:
        if len(encoder.tokenizer(value, truncation=False)["input_ids"]) > limit:
            raise ValueError(f"完整结构块超过 embedding 上限 {limit} tokens，未修改原索引")
    embeddings = (encoder.encode(embed_inputs, normalize_embeddings=True,
                                 batch_size=settings.embed_batch_size).tolist()
                  if embed_inputs else [])
    # 稀疏路（词权重）：同样吃 embed_inputs，这样《标题》+heading_path 也被计入词面，
    # 于是「桂电教〔2025〕28号」这类文号、以及「XX专业培养方案」这类专有名词在
    # 双路上都有一致的判别信息。
    sparse_vecs = (_encode_sparse(embed_inputs)
                   if settings.use_sparse and embed_inputs else [None] * len(embed_inputs))

    _delete_vectors(client, document_id)
    points = [
        models.PointStruct(
            id=document_id * 1000000 + u["chunk_idx"],
            vector=({"dense": emb, "sparse": sv} if sv is not None else {"dense": emb}),
            payload={
                "document_id": document_id,
                "chunk_idx": u["chunk_idx"],
                "source": title,
                "text": u["text"],                  # 明确字段的证据文本，不是表格源码
                "heading_path": u["heading_path"],  # 章节归属（溯源引用）
                "block_type": u["block_type"],
                "category": u["category"],
                **{key: u[key] for key in ("chunk_id", "chunking_version", "source_sha256",
                    "source_span", "parent_id", "section_parent_id", "section_span", "previous_id",
                    "next_id", "review_flags", "version_id", "content_id", "table_id", "row_id",
                    "row_number", *TABLE_PROOF_FIELDS) if key in u},
                # Table markup stays in Document.content, referenced by source_span.
                **({"raw_text": u["raw_text"]} if u["block_type"] == "paragraph" and "raw_text" in u else {}),
            },
        )
        for u, emb, sv in zip(units, embeddings, sparse_vecs)
    ]
    if points:
        batch_size = max(1, settings.index_upsert_batch_size)
        for start in range(0, len(points), batch_size):
            client.upsert(collection_name=settings.qdrant_collection,
                          points=points[start:start + batch_size], wait=True)
    actual = client.count(collection_name=settings.qdrant_collection, exact=True,
                          count_filter=models.Filter(must=[models.FieldCondition(
                              key="document_id", match=models.MatchValue(value=document_id))])).count
    if actual != len(points):
        raise RuntimeError("文档写入块数核对失败，未开放查询")
    from documents.catalog.document_metadata import record_document
    record_document(document_id, title, text, category, len(points))
    return len(points)


def prepare_add_document(title: str, text: str, source_type: str, category: str, *,
                         source_filename: str = '', asset_id: str | None = None,
                         parse_issues: dict | None = None,
                         units: list[dict] | None = None, verified_only: bool = False,
                         reviewed_edits: dict[str, str] | None = None,
                         auto_quality: bool = False):
    """Reserve maintenance before returning HTTP success, then run in background.

    The returned closure owns the OS lease until its finally block. No second
    upload can be accepted as 'processing' while an earlier task owns it.
    """
    import sys
    from database.db import Document, SessionLocal
    from documents.catalog.document_availability import snapshot, SourceUnavailable
    lease = writer_lock()
    lease.__enter__()
    processing = None
    try:
        with SessionLocal() as db:
            doc = db.query(Document).filter(Document.title == title).first()
            if auto_quality and (verified_only or (doc is not None and _document_review_policy(doc) is not None)):
                raise ValueError("该文档由人工审核流程维护，请在审核台提交新版本")
            state = snapshot()
            if state["status"] != "ready" and (
                    doc is None or state.get("updating_document") != str(doc.id)):
                raise SourceUnavailable("请先处理上次中断的文档任务")
            if doc is None:
                doc = Document(title=title, source_type=source_type,
                               category=category or "", status="processing")
                db.add(doc)
                db.commit()
                db.refresh(doc)
            processing = mutation(doc.id)
            processing.__enter__()
            doc.status = "processing"
            db.commit()
    except BaseException:
        info = sys.exc_info()
        try:
            if processing is not None:
                processing.__exit__(*info)
        finally:
            lease.__exit__(*info)
        raise

    def run():
        try:
            _add_document(title, text, source_type, category,
                          source_filename=source_filename, asset_id=asset_id,
                          parse_issues=parse_issues, units=units, verified_only=verified_only,
                          reviewed_edits=reviewed_edits, auto_quality=auto_quality)
        except BaseException:
            processing.__exit__(*sys.exc_info())
            raise
        else:
            processing.__exit__(None, None, None)
        finally:
            lease.__exit__(None, None, None)
    return run


_REVIEWED_INDEX = "reviewed_index"
_AUTO_QUALITY = "auto_quality"


def _document_review_policy(document) -> dict[str, str] | None:
    """None denotes a legacy upload. A dict requires explicit approval, even if empty."""
    metadata = document.source_metadata or {}
    if _REVIEWED_INDEX in metadata:
        return metadata[_REVIEWED_INDEX]
    # Existing staging records predate the marker. Recognize only exact published versions.
    from documents.review.staging_store import list_docs
    if document.content and any(item.get("ingested") and item.get("title") == document.title
                                and item.get("markdown") == document.content for item in list_docs()):
        return {}
    return None


def _add_document(title: str, text: str, source_type: str, category: str, *,
                  source_filename: str = '', asset_id: str | None = None,
                  parse_issues: dict | None = None,
                  units: list[dict] | None = None, verified_only: bool = False,
                  reviewed_edits: dict[str, str] | None = None,
                  auto_quality: bool = False) -> int:
    """文档入库：结构切块 → 向量化 → 写向量库 + 回写 PostgreSQL 元数据（含原文/分类）。

    对同 title 文档做覆盖式更新：先删旧向量，再写新向量；
    覆盖且未指定分类（category 为空）时继承旧分类。返回 document_id。
    """
    from database.db import Document, SessionLocal

    db = SessionLocal()
    try:
        existing = db.query(Document).filter(Document.title == title).first()
        from documents.catalog.document_availability import snapshot, SourceUnavailable
        state = snapshot()
        if state["status"] != "ready" and (
                existing is None or state.get("updating_document") != str(existing.id)):
            raise SourceUnavailable("请先处理上次中断的文档，未创建新的入库任务")
        if existing:
            doc = existing
            if category:
                doc.category = category
        else:
            doc = Document(title=title, source_type=source_type, category=category or "")
            db.add(doc)
            db.commit()
            db.refresh(doc)

        review_policy = (reviewed_edits or {}) if verified_only else _document_review_policy(doc)
        if review_policy is not None and not verified_only and doc.content != text:
            review_policy = {}
        try:
            with mutation(doc.id):
                doc.status = "processing"
                db.commit()
                doc.content = text
                doc.source_type = source_type
                doc.chunk_count = _index_document(doc.id, title, text,
                                                  category=doc.category or "",
                                                  units=units, review_policy=review_policy,
                                                  auto_quality=auto_quality)
                from documents.catalog.source_metadata import document_catalog, extract_metadata
                entry = document_catalog().get(str(doc.id), {})
                maintained = db.query(Document.source_metadata).filter(Document.id == doc.id).with_for_update().scalar()
                doc.source_metadata = dict(maintained or {}, extracted=extract_metadata(
                    title, text, source_filename=source_filename, scope=entry.get('scope')))
                if review_policy is not None:
                    doc.source_metadata = dict(doc.source_metadata, **{_REVIEWED_INDEX: review_policy})
                if auto_quality:
                    doc.source_metadata[_AUTO_QUALITY] = True
                else:
                    doc.source_metadata.pop(_AUTO_QUALITY, None)
                _refresh_sparse()
                from documents.catalog import document_repository
                document_repository.publish_in_session(
                    db, doc.id, text, title, doc.category or "", asset_id=asset_id,
                    parse_issues=parse_issues)
                doc.status = "ready"
                db.commit()
        except Exception:
            # Closing the session would otherwise roll this back to processing/ready.
            # This records failure; it does not claim Qdrant and SQL are transactional.
            document_id = doc.id
            db.rollback()
            failed = db.query(Document).filter(Document.id == document_id).first()
            if failed:
                failed.status = "failed"
                db.commit()
            raise
        db.commit()
        return doc.id
    finally:
        db.close()


def delete_document(document_id: int) -> None:
    with writer_lock(), mutation(document_id):
        _delete_document(document_id)


def _delete_document(document_id: int) -> None:
    """删除文档：同步删除向量与 PostgreSQL 元数据。"""
    ensure_collection()
    _delete_vectors(_get_client(), document_id)
    _refresh_sparse()

    from database.db import Document, SessionLocal

    db = SessionLocal()
    try:
        doc = db.query(Document).filter(Document.id == document_id).first()
        if doc:
            from documents.catalog.document_metadata import forget_document
            forget_document(document_id)
            db.delete(doc)
            db.commit()
    finally:
        db.close()


def get_stats() -> dict:
    """向量库统计：向量总数 + 文档总数。"""
    client = _get_client()
    vector_count = 0
    try:
        if client.collection_exists(settings.qdrant_collection):
            info = client.count(collection_name=settings.qdrant_collection)
            vector_count = info.count
    except Exception:
        pass

    from database.db import Document, SessionLocal

    db = SessionLocal()
    try:
        document_count = db.query(Document).count()
    finally:
        db.close()
    return {"vector_count": vector_count, "document_count": document_count}


def _get_doc_records(document_id: int) -> list[dict]:
    """从索引读回某文档的正文块和已审核表格行。"""
    client = _get_client()
    records, _ = client.scroll(
        collection_name=settings.qdrant_collection,
        scroll_filter=models.Filter(
            must=[
                models.FieldCondition(key="document_id", match=models.MatchValue(value=document_id)),
                _evidence_type_filter(),
            ]
        ),
        limit=100000,
        with_payload=True,
    )
    return [record.payload for record in records if _is_indexed_evidence(record.payload or {})]


def get_document_chunks(document_id: int) -> list[dict]:
    """按 chunk_idx 顺序返回某文档的全部块（供后台分块预览）。"""
    records = _get_doc_records(document_id)
    records.sort(key=lambda r: r.get("chunk_idx", 0))
    return [
        {"chunk_idx": int(r.get("chunk_idx", i)),
         "text": r.get("text", ""),
         "source": r.get("source", ""),
         "heading_path": r.get("heading_path") or [],
         "block_type": r.get("block_type") or "",
         **{k: r[k] for k in ("document_id", "chunk_id", "source_sha256", "section_parent_id",
                             "previous_id", "next_id",
                             "chunking_version", "raw_text", "display_html", "source_span", "section_span", "parent_id",
                             "review_flags", "table_id", "row_id", "row_number", *TABLE_PROOF_FIELDS) if k in r}}
        for i, r in enumerate(records)
    ]


def reindex_document(document_id: int) -> None:
    with writer_lock():
        from database.db import Document, SessionLocal
        with SessionLocal() as db:
            doc = db.query(Document).filter(Document.id == document_id).first()
            if doc is None or not doc.content:
                raise RuntimeError("文档不存在或缺少原文，请重新上传后再重建")
        with mutation(document_id):
            _reindex_document(document_id)


def _reindex_document(document_id: int, *, refresh_sparse: bool = True) -> None:
    """重建单文档索引：从存储的原文重新做结构切分并重新向量化。"""
    from database.db import Document, SessionLocal

    db = SessionLocal()
    try:
        doc = db.query(Document).filter(Document.id == document_id).first()
        if not doc:
            raise RuntimeError("文档不存在")
        if not doc.content:
            raise RuntimeError("该文档缺少原文（旧数据），请重新上传后再重建")
        doc.status = "processing"
        db.commit()
        review_policy = _document_review_policy(doc)
        auto_quality = (doc.source_metadata or {}).get(_AUTO_QUALITY) is True
        doc.chunk_count = _index_document(document_id, doc.title, doc.content,
                                          category=doc.category or "", review_policy=review_policy,
                                          auto_quality=auto_quality and review_policy is None)
        if review_policy is not None:
            doc.source_metadata = dict(doc.source_metadata or {}, **{_REVIEWED_INDEX: review_policy})
        if refresh_sparse:
            _refresh_sparse()
        from documents.catalog import document_repository
        document_repository.publish_in_session(
            db, document_id, doc.content, doc.title, doc.category or "")
        doc.status = "ready"
        db.commit()
    except Exception:
        db.rollback()
        doc = db.query(Document).filter(Document.id == document_id).first()
        if doc:
            doc.status = "failed"
            db.commit()
        raise
    finally:
        db.close()


def reindex_all() -> None:
    """全量重建索引（跳过缺少原文的旧数据）；稀疏词表全库只重建一次。"""
    from database.db import Document, SessionLocal

    db = SessionLocal()
    try:
        docs = db.query(Document).all()
    finally:
        db.close()
    with writer_lock():
        for doc in docs:
            if not doc.content:
                continue
            with mutation(doc.id):
                _reindex_document(doc.id, refresh_sparse=False)
        _refresh_sparse()
