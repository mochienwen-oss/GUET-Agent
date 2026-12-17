"""Versioned, checked, local-only sidecar for BGE child embeddings."""
import hashlib
import json
import math
import os
from pathlib import Path
import re
import struct
import tempfile

from .ingest import safe_stat
from .search import HybridIndex

_MAGIC = b"GUBGE1\0\0"
_SCHEMA = "guet-regulations-child-bge-cosine-v1:search_text"
_MAX_DIM = 4096
_MAX_BYTES = 256 * 1024 * 1024
_HEADER = struct.Struct("<8sI")


def _manifest(snapshot, model_fingerprint):
    if not re.fullmatch(r"[a-f0-9]{64}", model_fingerprint or ""):
        raise ValueError("verified BGE model/config fingerprint required")
    if not re.fullmatch(r"[a-f0-9]{64}", snapshot.fingerprint or "") or not snapshot.children:
        raise ValueError("verified child snapshot fingerprint required")
    digest = hashlib.sha256()
    for child in snapshot.children:
        digest.update(json.dumps(
            (child.child_id, child.parent_section_id, child.search_text),
            ensure_ascii=False, separators=(",", ":"),
        ).encode("utf-8"))
        digest.update(b"\n")
    return {"schema": _SCHEMA, "snapshot": snapshot.fingerprint, "model": model_fingerprint,
            "child_order_sha256": digest.hexdigest(), "rows": len(snapshot.children)}


def _checked_path(path):
    path = Path(path).absolute()
    for parent in reversed(path.parents):
        safe_stat(parent)
    if path.exists() or path.is_symlink():
        safe_stat(path)
    return path


def write_embedding_sidecar(snapshot, vectors_path, vectors, *, model_fingerprint):
    """Write in snapshot.children order; atomically replace only after verification."""
    path = _checked_path(vectors_path)
    manifest = _manifest(snapshot, model_fingerprint)
    vectors = iter(vectors)
    try:
        first = tuple(float(item) for item in next(vectors))
    except StopIteration as exc:
        raise ValueError("missing BGE vectors") from exc
    dim = len(first)
    if not 1 <= dim <= _MAX_DIM or dim * manifest["rows"] * 4 > _MAX_BYTES:
        raise ValueError("invalid BGE sidecar size")
    pack = struct.Struct(f"<{dim}f")
    body = bytearray()
    for i in range(manifest["rows"]):
        try:
            vector = first if not i else tuple(float(item) for item in next(vectors))
        except StopIteration as exc:
            raise ValueError("fewer vectors than searchable children") from exc
        if len(vector) != dim or not all(math.isfinite(x) for x in vector):
            raise ValueError("invalid BGE vector")
        try:
            rounded = pack.pack(*vector)
        except (OverflowError, struct.error) as exc:
            raise ValueError("invalid BGE float32 vector") from exc
        norm = math.hypot(*pack.unpack(rounded))
        if not norm or not math.isfinite(norm):
            raise ValueError("invalid BGE float32 vector magnitude")
        body.extend(rounded)
    exhausted = object()
    if next(vectors, exhausted) is not exhausted:
        raise ValueError("more vectors than searchable children")
    manifest.update(dim=dim, vector_sha256=hashlib.sha256(body).hexdigest())
    meta = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode("ascii")
    fd, name = tempfile.mkstemp(prefix=".regulations-bge-", suffix=".tmp", dir=path.parent)
    temp = Path(name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(_HEADER.pack(_MAGIC, len(meta)))
            handle.write(meta)
            handle.write(body)
            handle.flush()
            os.fsync(handle.fileno())
        _load_vectors(snapshot, temp, model_fingerprint=model_fingerprint)
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def _load_vectors(snapshot, vectors_path, *, model_fingerprint):
    path = _checked_path(vectors_path)
    expected = _manifest(snapshot, model_fingerprint)
    if path.stat().st_size > _MAX_BYTES + 4096:
        raise ValueError("oversize BGE sidecar")
    with path.open("rb") as handle:
        prefix = handle.read(_HEADER.size)
        if len(prefix) != _HEADER.size:
            raise ValueError("short BGE sidecar")
        magic, size = _HEADER.unpack(prefix)
        if magic != _MAGIC or not 1 <= size <= 4096:
            raise ValueError("unknown BGE sidecar format")
        manifest = json.loads(handle.read(size))
        if not isinstance(manifest, dict) or any(manifest.get(key) != value for key, value in expected.items()):
            raise ValueError("BGE snapshot/order/model mismatch")
        dim = manifest.get("dim")
        if type(dim) is not int or not 1 <= dim <= _MAX_DIM:
            raise ValueError("invalid BGE dimension")
        expected_bytes = dim * expected["rows"] * 4
        if expected_bytes > _MAX_BYTES:
            raise ValueError("oversize BGE vector block")
        block = handle.read(expected_bytes + 1)
        if len(block) != expected_bytes or hashlib.sha256(block).hexdigest() != manifest.get("vector_sha256"):
            raise ValueError("BGE vector size or digest mismatch")
    return struct.iter_unpack(f"<{dim}f", block)


def load_hybrid_index(snapshot, vectors_path, embed_query, *, model_fingerprint):
    vectors = _load_vectors(snapshot, vectors_path, model_fingerprint=model_fingerprint)
    return HybridIndex(snapshot.children, vectors, embed_query)
