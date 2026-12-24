"""Read a configured immutable campus regulations snapshot, never a live index."""
import logging
from functools import lru_cache
from threading import RLock
from pathlib import Path

from core.config import settings

log = logging.getLogger(__name__)

_STATUS_TEXT = {
    'ok': '原文条款',
    'clarify': '请补充文件名或适用版本。',
    'not_found': '暂未找到相关原文。',
    'out_of_scope': '这个问题不在桂电规章制度资料范围内。',
    'unavailable': '规章制度资料暂不可用。',
}


def answer_status_text(status):
    return _STATUS_TEXT[status]


def _rows_for_snapshot(snapshot):
    from dataclasses import asdict

    rows = []
    for record in snapshot.records:
        row = asdict(record)
        headings = row.get('heading_path') or ()
        pages = row.get('pdf_pages') or ()
        source = row.get('source_file')
        row.update(version=row.get('version_id'), status=row.get('version_status'),
                   source_ref=source, section_path=list(headings),
                   heading=headings[-1] if headings else None, page=pages[0] if pages else None)
        from .policy_coverage import revision_metadata
        row.update(revision_metadata(row))
        rows.append(row)
    from .policy_coverage import annotate_revisions
    return annotate_revisions(rows)


def _load_records(path):
    # Build/evaluation helper only. Never used to bypass dense search in serving.
    from knowledge.regulations.index_store import load_index
    return _rows_for_snapshot(load_index(path))


_CACHE_LOCK = RLock()


def _artifact_signature(path):
    path = Path(path)
    if not path.is_absolute():
        raise ValueError('regulations artifacts must be absolute local paths')
    resolved = path.resolve(strict=True)
    if resolved != path or not resolved.is_file():
        raise ValueError('regulations artifact not a regular configured file')
    stat = resolved.stat()
    return (resolved, stat.st_size, stat.st_mtime_ns, stat.st_ino)


@lru_cache(maxsize=1)
def _runtime(snapshot_signature, vectors_signature, model_path, model_identity, device):
    from knowledge.regulations.bge import DIMENSIONS, LocalBGE
    from knowledge.regulations.hybrid import load_hybrid_index
    from knowledge.regulations.index_store import load_index

    snapshot = load_index(snapshot_signature[0])
    encoder = None
    inference_lock = RLock()

    def embed_query(query):
        with inference_lock:
            if encoder is None:
                raise ValueError('BGE encoder not yet available')
            return encoder.embed_query(query)

    # Validate and bind the sidecar before instantiating 2.27GB model weights.
    index = load_hybrid_index(snapshot, vectors_signature[0],
                             embed_query, model_fingerprint=model_identity)
    if getattr(index, 'dimension', getattr(index, '_dimension', None)) != DIMENSIONS:
        raise ValueError('regulations BGE dimension mismatch')
    if (_artifact_signature(snapshot_signature[0]) != snapshot_signature
            or _artifact_signature(vectors_signature[0]) != vectors_signature):
        raise ValueError('regulations snapshot changed during load')
    encoder = LocalBGE(model_path, device)
    if encoder.fingerprint != model_identity:
        raise ValueError('regulations BGE changed during validation')
    return _rows_for_snapshot(snapshot), index


def query_regulations(query, *, snapshot_path=None, limit=5, answerability_judge=None,
                      require_answerability=False, approved_public_sha256=frozenset(),
                      trusted_local_judge=False, judge_timeout=5.0, related=False, ranking_query=None, ranking_queries=()):
    """Normal callers never transmit content; optional gate is explicitly injected."""
    from knowledge.regulations.guarded_regulations import run_guarded_regulations

    return run_guarded_regulations(
        query, lambda part: _retrieve_regulations(part,snapshot_path=snapshot_path,limit=limit,related=related,ranking_query=ranking_query,ranking_queries=ranking_queries),
        judge=answerability_judge, require_judge=require_answerability,
        approved_public_sha256=approved_public_sha256, trusted_local=trusted_local_judge,
        timeout=judge_timeout, limit=limit,
    )


def selected_regulations(question,scope,*,limit,ranking_queries=()):
    """Only the bound public action may enter local retrieval without a second router."""
    from .regulation_intent import PublicScope
    if not isinstance(scope,PublicScope) or not scope.permits(question):
        return dict(status="out_of_scope",reason="unbound_public_action",cards=[])
    return _retrieve_regulations(question,limit=limit,related=True,ranking_queries=ranking_queries,selection=scope)

def _retrieve_regulations(query, *, snapshot_path=None, limit=5, related=False, ranking_query=None, ranking_queries=(),selection=None):
    """Internal callback: only raw guarded queries or a host-selected public scope enter here."""
    from knowledge.regulations.bge import model_fingerprint
    from knowledge.regulations.search import _search_approved_sections

    configured = settings.regulations_snapshot_path if snapshot_path is None else snapshot_path
    vectors, model = settings.regulations_vectors_path, settings.regulations_bge_model_path
    if not configured or not vectors or not model:
        return {'status': 'unavailable', 'reason': 'hybrid_snapshot_not_configured', 'cards': []}
    try:
        signature = _artifact_signature(configured)
        vector_signature = _artifact_signature(vectors)
        identity = model_fingerprint(model)
        with _CACHE_LOCK:
            records, hybrid = _runtime(signature, vector_signature, str(model), identity,
                                       settings.regulations_bge_device)
        return _search_approved_sections(query,records, limit=limit, hybrid=hybrid, related=related, ranking_query=ranking_query, ranking_queries=ranking_queries,selection=selection)
    except (OSError, ValueError, TypeError, KeyError) as error:
        log.warning('regulations_hybrid_unavailable kind=%s', type(error).__name__)
        return {'status': 'unavailable', 'reason': 'hybrid_snapshot_unavailable', 'cards': []}
