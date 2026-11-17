# -*- coding: utf-8 -*-
"""batch_ingest_plans.py —— 培养方案目录 PDF 批量入库（生产全链）。

用法:
  python scripts/documents/batch_ingest_plans.py [--resume] [--limit N] [--only 关键词]

四个阶段：
  Phase 0  恢复中断状态：recover_interrupted() + availability failed→ready 复位
           （本脚本是唯一写者；per-doc failed 状态保留，查询侧 require_source 仍拦截）
  Phase 1  预解析全部目标文件（plan_source.convert_plan_pdf，板块裁剪确定性主路）
           —— fail-fast：解析失败的文件在入库前剔除并记录
  Phase 2  BM25 词表：用与入库同一条切分路径（build_chunks(text, "培养方案")）的
           块文本建语料级词表并落盘 model/bm25_vocab.json
           （_encode_sparse 要求词表先在；_refresh_sparse 每份入库后会全库重建）
  Phase 3  逐份入库：质量门 → save_asset → prepare_add_document + task()
           （bge-m3 dense + BM25 sparse + 逻辑表 + 版本，同事务）
           → extract + publish_curriculum（课程/模块/要求/统计/规则业务表）
           → rule_index.index_plan_rules（规则原文进 pgvector collection=curriculum_rules，
             dense-only——与生产查询侧 fusion.attach_curriculum_rules 的调用方式一致）
           单份失败不中断批次：记录 traceback 并复位 availability，继续下一份。

进度落 run/batch_ingest/progress.jsonl（每文档一行）；--resume 跳过已成功的标题。
失败文档在重跑时按同 title 覆盖式重建。
"""
import argparse
import hashlib
import json
import sys
import time
import traceback
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))


def _reset_availability_ready(reason: str) -> None:
    """唯一写者场景下的管理员级复位：failed→ready，保留 per-doc 状态。

    mutation 的失败路径会把全局 status 置 failed 且只放行"同一文档重试"；
    批量脚本需要对**其他**独立文档继续工作，故在批首与每份失败后复位全局标记。
    per-doc 的 failed 记录不动——require_source 仍会拒绝查询未完成文档。
    """
    from documents.catalog.document_availability import _save, snapshot

    data = snapshot()
    if data["status"] != "ready":
        old = data["status"]
        data.update(status="ready", revision=uuid4().hex, updating_document=None)
        _save(data)
        print(f"availability: {old} -> ready ({reason})", flush=True)


def main() -> int:
    ap = argparse.ArgumentParser(description="培养方案 PDF 批量入库（生产全链）")
    ap.add_argument("--source-dir", default=str(ROOT / "guet数据文件" / "培养方案"))
    ap.add_argument("--progress", default=str(ROOT / "run" / "batch_ingest" / "progress.jsonl"))
    ap.add_argument("--resume", action="store_true", help="跳过 progress 里已成功的标题")
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--only", default=None, help="只处理文件名含此关键词的 PDF")
    args = ap.parse_args()

    from documents.ingest import mdify, plan_source
    from documents.catalog import table_repository
    from documents.catalog.document_chunks import build_chunks
    from documents.curriculum import extract, publish_curriculum
    from documents.curriculum.rule_index import index_plan_rules
    from agent.tools.search_regulations.scripts.index_ops import bm25
    from agent.tools.search_regulations.scripts.index_ops.indexing import (
        prepare_add_document,
    )
    from documents.catalog.document_availability import recover_interrupted
    import database.curriculum_models  # noqa: F401 —— 注册 7 张业务表
    from database.curriculum_models import CurriculumPlan
    from database.db import Base, Document, SessionLocal, engine

    Base.metadata.create_all(bind=engine)  # 幂等：只建缺失表

    files = sorted(Path(args.source_dir).glob("*.pdf"))
    if args.only:
        files = [f for f in files if args.only in f.name]
    if args.limit:
        files = files[: args.limit]

    done = set()
    progress_path = Path(args.progress)
    if args.resume and progress_path.exists():
        for line in progress_path.read_text(encoding="utf-8").splitlines():
            try:
                rec = json.loads(line)
            except Exception:
                continue
            if rec.get("ok"):
                done.add(rec.get("title"))
        print(f"resume: 跳过已完成 {len(done)} 份", flush=True)

    # ---- Phase 0: 恢复上次中断/失败留下的全局标记 ----
    recover_interrupted()
    _reset_availability_ready("batch start")

    # ---- Phase 1: 预解析（fail-fast）----
    parsed = {}  # title -> (markdown, stats)，保持文件序
    results = []
    t_batch = time.time()

    def _record(rec):
        with open(progress_path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        results.append(rec)

    for path in files:
        title = path.stem
        if title in done:
            continue
        rec = {"file": path.name, "title": title}
        t0 = time.time()
        try:
            content = path.read_bytes()
            markdown, stats = plan_source.convert_plan_pdf(
                content, log=lambda *a, **k: None)
            parsed[title] = (markdown, stats)
        except Exception as exc:  # noqa: BLE001
            rec.update(ok=False, phase="parse",
                       error=f"{type(exc).__name__}: {exc}",
                       traceback=traceback.format_exc()[-2500:],
                       elapsed_s=round(time.time() - t0, 1))
            print(f"[parse] FAIL {title}: {rec['error']}", flush=True)
            _record(rec)

    if not parsed:
        summary = {"ran": len(results), "ok": 0, "fail": len(results),
                   "elapsed_s": round(time.time() - t_batch, 1),
                   "failures": [{"file": r["file"], "error": r.get("error")}
                                for r in results if not r.get("ok")]}
        progress_path.with_suffix(".summary.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(summary, ensure_ascii=False, indent=2), flush=True)
        return 1

    # ---- Phase 2: BM25 词表（语料级，与入库同一切分路径）----
    chunk_texts = []
    for title, (markdown, _stats) in parsed.items():
        chunk_texts.extend(u["text"] for u in build_chunks(markdown, "培养方案"))
    vocab = bm25.build_vocab(chunk_texts)
    bm25.save_vocab(vocab)
    print(f"bm25 vocab: {len(vocab['terms'])} terms / {len(chunk_texts)} chunks "
          f"({len(parsed)} 份)", flush=True)

    # ---- Phase 3: 逐份入库 ----
    for idx, (title, (markdown, stats)) in enumerate(parsed.items(), 1):
        rec = {"file": title + ".pdf", "title": title}
        t0 = time.time()
        try:
            units = build_chunks(markdown, "培养方案")
            gate = list(mdify.quality_reasons(
                markdown, pages=stats.get("pages"), stats=stats))
            if gate:
                raise RuntimeError("质量门未过: " + "; ".join(gate))

            asset_id = table_repository.save_asset(
                title + ".pdf",
                (Path(args.source_dir) / (title + ".pdf")).read_bytes(),
                parsed_markdown=markdown)
            parse_issues = {
                "source": stats.get("source"),
                "pages_total": stats.get("pages_total"),
                "pages_kept": stats.get("pages_kept"),
                "section_pages": (stats.get("section_pages") or {}).get("pages"),
                "page_parse_errors": stats.get("page_parse_errors") or {},
            }
            task = prepare_add_document(
                title, markdown, "pdf", "培养方案",
                source_filename=title + ".pdf", asset_id=asset_id,
                parse_issues=parse_issues)
            task()  # 同步：向量 + 逻辑表 + 版本（writer_lock 窗口内同事务）

            with SessionLocal() as db:
                doc = db.query(Document).filter(Document.title == title).first()
                if doc is None or doc.status != "ready":
                    raise RuntimeError(
                        f"入库后文档状态异常: {doc.status if doc else 'missing'}")
                document_id = doc.id
                db.commit()

            version_id = hashlib.sha256(markdown.encode("utf-8")).hexdigest()
            with SessionLocal() as db:
                units2 = build_chunks(markdown, "培养方案",
                                      document_id=document_id, version_id=version_id)
                payload = extract(markdown, units2, document_id=document_id,
                                  version_id=version_id, title=title,
                                  category="培养方案")
                publish_curriculum(db, payload)
                db.commit()
                plan = db.query(CurriculumPlan).filter_by(
                    document_id=document_id, version_id=version_id).first()
                plan_id = plan.id

            with SessionLocal() as db:
                plan_obj = db.get(CurriculumPlan, plan_id)
                rule_idx = index_plan_rules(db, plan_obj)

            counts = payload.get("counts") or {}
            rec.update(
                ok=True, document_id=document_id, version_id=version_id,
                plan_id=plan_id, counts=counts,
                major=(payload.get("plan") or {}).get("major_name"),
                year=(payload.get("plan") or {}).get("admission_year"),
                pages_total=stats.get("pages_total"),
                pages_kept=stats.get("pages_kept"),
                located=stats.get("located"), source=stats.get("source"),
                chunks=len(units),
                table_units=sum(u["block_type"] == "table" for u in units),
                rule_points=rule_idx.get("points"),
                elapsed_s=round(time.time() - t0, 1),
            )
            print(f"[{idx}/{len(parsed)}] OK {title} doc={document_id} "
                  f"plan={plan_id} major={rec['major']} courses={counts.get('courses')} "
                  f"kept={rec['pages_kept']} rules={rule_idx.get('points')} "
                  f"{rec['elapsed_s']}s", flush=True)
        except Exception as exc:  # noqa: BLE001 —— 单份失败不中断批次
            rec.update(ok=False, phase="ingest",
                       error=f"{type(exc).__name__}: {exc}",
                       traceback=traceback.format_exc()[-2500:],
                       elapsed_s=round(time.time() - t0, 1))
            print(f"[{idx}/{len(parsed)}] FAIL {title}: {rec['error']}", flush=True)
            print(traceback.format_exc()[-1500:], flush=True)
            # 失败会把全局 availability 置 failed（只放行同文档重试）；
            # 复位以继续处理其余独立文档。per-doc failed 保留。
            try:
                _reset_availability_ready(f"continue after {title}")
            except Exception:  # noqa: BLE001
                print("availability 复位失败:", traceback.format_exc()[-500:],
                      flush=True)
        _record(rec)

    summary = {
        "ran": len(results),
        "ok": sum(1 for r in results if r.get("ok")),
        "fail": sum(1 for r in results if not r.get("ok")),
        "elapsed_s": round(time.time() - t_batch, 1),
        "failures": [
            {"file": r["file"], "phase": r.get("phase"), "error": r.get("error")}
            for r in results if not r.get("ok")
        ],
    }
    progress_path.with_suffix(".summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2), flush=True)
    return 0 if summary["fail"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
