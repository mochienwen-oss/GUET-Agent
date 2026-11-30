# rule_index.py —— Phase 3：规则原文语义检索（复用现有组件，不建第二套框架）
#
# 复用面（任务三.1 先查现状后动手）：
#   * 向量存储：PostgresIndex（knowledge_chunks/knowledge_bm25/knowledge_collections，
#     collection 隔离，dense vector(1024) + BM25 稀疏）；
#   * Embedding：bge-m3 本地模型（settings.embed_model），normalize_embeddings=True，
#     维度与正式库 vector(1024) 一致——不换模型、不改维度；
#   * 检索：dense 单路（规则为短文本笔记，语义召回足够；不建第二套稀疏词表）。
#
# 关联（任务三.4）：每个检索点的 payload 带 rule_id / plan_id / document_id /
# version_id / scope / review_status / source_page / table_id / note_id；
# 命中后从 curriculum_rules **回读数据库原文**（DB 是唯一事实源）。
#
# 诚实约束（任务三.5/7）：verified_only=True 时 pending 命中只计数不返回
# （pending_hits），保证"返回的原文都是已验证的"；pending 不等于不存在。
from dataclasses import dataclass
import hashlib
from types import SimpleNamespace

from database.curriculum_models import CurriculumModule, CurriculumRule

VERIFIED = "verified"
RULE_COLLECTION = "curriculum_rules"
_RRF_K = 60


#: 进程内单例：bge-m3 加载一次（attach/检索/索引共用，避免重复占显存/内存）
_ENCODER_SINGLETON = None


def _default_encoder() -> "RuleEncoder":
    global _ENCODER_SINGLETON
    if _ENCODER_SINGLETON is None:
        _ENCODER_SINGLETON = RuleEncoder()
    return _ENCODER_SINGLETON


def _point_id(rule_id: str) -> int:
    """rule_id → 稳定 point_id（同 rule 重索引覆盖，不漂移）。"""
    return int(hashlib.sha1(rule_id.encode("utf-8")).hexdigest()[:14], 16)


@dataclass
class RuleEncoder:
    """bge-m3 编码器（懒加载，复用 settings.embed_model / embed_device）。"""

    _st = None

    def encoder(self):
        if self._st is None:
            from sentence_transformers import SentenceTransformer

            from core.config import settings
            device = None if settings.embed_device == "auto" else {
                "device": settings.embed_device}
            self._st = SentenceTransformer(settings.embed_model, **(device or {}))
        return self._st

    def dimension(self) -> int:
        return self.encoder().get_sentence_embedding_dimension() or 1024

    def encode(self, texts):
        return self.encoder().encode(texts, normalize_embeddings=True,
                                     show_progress_bar=False)


@dataclass
class _Filter:
    """PostgresIndex._conditions 兼容的最小过滤结构（payload 等值）。"""

    must: list
    should: list = None
    must_not: list = None
    min_should: None = None


def _plan_filter(plan_id: int | None):
    if plan_id is None:
        return None
    return _payload_filter(plan_id=int(plan_id))


def _payload_filter(**kv):
    """payload 等值过滤（PostgresIndex 仅支持 must 等值）。"""
    return _Filter(must=[SimpleNamespace(key=key, match=SimpleNamespace(value=value))
                         for key, value in kv.items()])


def _module_paths(session, plan_id: int) -> dict:
    rows = (session.query(CurriculumModule)
            .filter(CurriculumModule.plan_id == plan_id).all())
    return {row.id: row for row in rows}


def rule_chunk_text(rule: CurriculumRule, plan, modules: dict) -> str:
    """检索文本 = 方案范围前缀 + 模块路径 + 标题 + 完整原文。

    ★ 原文一句不改地进入检索文本；payload.raw_text 与 DB 原文都保留完整版。
    """
    prefix = f"{plan.major_name}{plan.admission_year}级{plan.education_level}培养方案"
    module = modules.get(rule.module_id)
    parts = [prefix]
    if module is not None and getattr(module, "path", None):
        parts.append(" / ".join(module.path))
    if rule.title:
        parts.append(rule.title)
    parts.append(rule.raw_text)
    return "。".join(part for part in parts if part)


def _get_index(session):
    from agent.tools.search_regulations.scripts.index_ops.postgres_index import (
        PostgresIndex,
    )
    return PostgresIndex(session.get_bind())


def _ensure_collection(index, collection: str, dimension: int):
    if not index.collection_exists(collection):
        index.create_collection(
            collection,
            {"dense": SimpleNamespace(size=dimension)},
            {},
        )


def index_plan_rules(session, plan, *, collection: str = RULE_COLLECTION,
                     encoder: RuleEncoder | None = None) -> dict:
    """把一份培养方案的 curriculum_rules 写入规则 collection（幂等重建）。

    未核实的规则**同样入索引**（payload 带 review_status），由查询侧闸门决定
    是否作为确定性事实返回——这样人工核验一条就能立即生效，无需重建索引。
    """
    encoder = encoder or _default_encoder()
    index = _get_index(session)
    _ensure_collection(index, collection, encoder.dimension())

    modules = _module_paths(session, plan.id)
    rules = (session.query(CurriculumRule)
             .filter(CurriculumRule.plan_id == plan.id)
             .order_by(CurriculumRule.id).all())

    texts = [rule_chunk_text(rule, plan, modules) for rule in rules]
    vectors = encoder.encode(texts) if texts else []

    points = []
    for rule, text, vector in zip(rules, texts, vectors):
        points.append(SimpleNamespace(
            id=_point_id(rule.rule_id),
            payload={
                "kind": "curriculum_rule",
                "rule_id": rule.rule_id,
                "plan_id": plan.id,
                "major_name": plan.major_name,
                "admission_year": plan.admission_year,
                "document_id": rule.document_id,
                "version_id": rule.version_id,
                "rule_type": rule.rule_type,
                "title": rule.title,
                "scope": None,
                "module_id": rule.module_id,
                "review_status": rule.review_status,
                "source_page": rule.source_page,
                "table_id": rule.table_id,
                "note_id": rule.note_id,
                "chunk_text": text,
            },
            vector={"dense": [float(x) for x in vector]},
        ))
    # ★ 幂等且安全：先 upsert（同 rule_id 覆盖），成功后才清理陈旧点——
    #   任何一步失败，原有可用索引原样保留（任务五.4）。
    if points:
        index.upsert(collection, points)

    stale_ids = []
    existing, _next = index.scroll(collection, scroll_filter=_plan_filter(plan.id),
                                   limit=1000)
    current_ids = {point.id for point in points}
    for old in existing:
        if old.id not in current_ids:
            stale_ids.append(old.payload.get("rule_id"))
    for rule_id in stale_ids:
        index.delete(collection, points_selector=SimpleNamespace(
            filter=_payload_filter(plan_id=plan.id, rule_id=rule_id)))
    return {"collection": collection, "rules": len(rules), "points": len(points),
            "stale_removed": len(stale_ids)}


def _fuse(dense_points, sparse_points):
    scores: dict[int, float] = {}
    payloads: dict[int, dict] = {}
    for points in (dense_points, sparse_points):
        for rank, point in enumerate(points):
            scores[point.id] = scores.get(point.id, 0.0) + 1.0 / (_RRF_K + rank + 1)
            payloads.setdefault(point.id, point.payload)
    ranked = sorted(scores.items(), key=lambda item: (-item[1], item[0]))
    return [(point_id, score, payloads[point_id]) for point_id, score in ranked]


def search_rules(session, query: str, *, plan_id: int | None = None,
                 collection: str = RULE_COLLECTION, top_k: int = 5,
                 encoder: RuleEncoder | None = None,
                 verified_only: bool = True) -> dict:
    """规则检索：dense 语义召回 → 按 rule_id 回读 DB 完整原文。

    verified_only=True（默认）时 pending 命中不返回，只计入 pending_hits——
    提醒"可能有未核验的规则未出现在结果里"，不把遗漏当作不存在。
    """
    if not (query or "").strip():
        return {"status": "invalid_request", "message": "query 不能为空",
                "items": [], "pending_hits": 0}
    encoder = encoder or _default_encoder()
    index = _get_index(session)
    if not index.collection_exists(collection):
        return {"status": "not_found", "message": f"规则索引 {collection} 尚未建立",
                "items": [], "pending_hits": 0}

    plan_filter = _plan_filter(plan_id)
    question_vector = encoder.encode([query])[0]
    dense = index.query_points(
        collection, query=[float(x) for x in question_vector],
        using="dense", limit=max(top_k * 4, 20), query_filter=plan_filter).points

    fused = _fuse(dense, [])[: max(top_k * 3, top_k)]

    by_rule: dict[str, dict] = {}
    for _point_id_, _score, payload in fused:
        by_rule.setdefault(payload.get("rule_id"), payload)

    rows = []
    if by_rule:
        rows = (session.query(CurriculumRule)
                .filter(CurriculumRule.rule_id.in_(list(by_rule)))
                .all())
    rows_by_id = {row.rule_id: row for row in rows}

    items, pending_hits = [], 0
    modules_by_plan: dict[int, dict] = {}
    for point_id, score, payload in fused:
        row = rows_by_id.get(payload.get("rule_id"))
        if row is None:
            continue
        if row.review_status != VERIFIED:
            pending_hits += 1
            if verified_only:
                continue
        module = None
        if row.module_id is not None:
            if row.plan_id not in modules_by_plan:
                modules_by_plan[row.plan_id] = _module_paths(session, row.plan_id)
            module = modules_by_plan[row.plan_id].get(row.module_id)
        items.append({
            "rule_id": row.rule_id,
            "rule_type": row.rule_type,
            "title": row.title,
            "scope": payload.get("scope"),
            "review_status": row.review_status,
            "verified": row.review_status == VERIFIED,
            "score": round(score, 6),
            "raw_text": row.raw_text,               # DB 原文，完整返回
            "module_path": list(module.path) if module is not None else [],
            "source": {
                "plan_id": row.plan_id,
                "document_id": row.document_id,
                "version_id": row.version_id,
                "table_id": row.table_id,
                "note_id": row.note_id,
                "page": row.source_page,
            },
        })
        if len(items) >= top_k:
            break

    return {
        "status": "ok" if items else "not_found",
        "query": query,
        "plan_id": plan_id,
        "items": items,
        "pending_hits": pending_hits,
        "completeness": (None if not pending_hits else {
            "status": "incomplete", "pending_count": pending_hits,
            "reason": f"有 {pending_hits} 条未核验规则命中但未作为确定性事实返回",
        }),
    }
