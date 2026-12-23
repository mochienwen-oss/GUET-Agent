"""Single-file, immutable, verified regulation snapshot storage."""
from dataclasses import asdict
import json
import os
from pathlib import Path
import sqlite3
import tempfile
from .contracts import CorpusError, SectionRecord, Snapshot
from .ingest import CHILD_SCHEMA, canonical, read_corpus, require, safe_stat, snapshot

_SCHEMA = CHILD_SCHEMA
_TUPLE_FIELDS = ("heading_path", "pdf_pages", "projections", "source_urls")

def load_index(path: Path) -> Snapshot:
    path = Path(path).absolute()
    try:
        for parent in reversed(path.parents):
            safe_stat(parent)
        safe_stat(path)
        db = sqlite3.connect(path.as_uri()+"?mode=ro&immutable=1", uri=True)
        try:
            db.execute("PRAGMA query_only=ON")
            db.execute("PRAGMA trusted_schema=OFF")
            require(db.execute("PRAGMA quick_check").fetchall() == [("ok",)], "SQLite integrity check failed")
            rows = db.execute("SELECT schema_version, fingerprint, diagnostics, count FROM snapshot").fetchall()
            require(len(rows)==1 and rows[0][0] in (_SCHEMA,3),"unknown or missing snapshot schema")
            _, fingerprint, encoded_diagnostics, count = rows[0]
            records, seen = [], set()
            diagnostics = json.loads(encoded_diagnostics)
            require(isinstance(diagnostics,list) and all(isinstance(x,str) for x in diagnostics),
                    "invalid snapshot diagnostics")
            for ordinal,payload in db.execute("SELECT ordinal, payload FROM evidence ORDER BY ordinal"):
                obj = json.loads(payload)
                for field in _TUPLE_FIELDS:
                    require(isinstance(obj[field],list),f"invalid evidence field {field}")
                    obj[field] = tuple(obj[field])
                row = SectionRecord(**obj)
                require(ordinal==len(records) and row.section_id not in seen,"repeated or misordered evidence")
                seen.add(row.section_id)
                records.append(row)
            if rows[0][0] == 3:
                from .contextual import assemble
                contexts=dict(db.execute("SELECT id,cue FROM retrieval_context"))
                notes=[json.loads(x) for x, in db.execute("SELECT payload FROM source_conflict ORDER BY ordinal")]
                result=assemble(records,diagnostics,contexts,notes)
            else:
                result = snapshot(records,diagnostics)
            child_payloads = tuple(db.execute("SELECT ordinal, payload FROM child_evidence ORDER BY ordinal"))
            expected = tuple((i, canonical(asdict(child))) for i,child in enumerate(result.children))
            require(child_payloads == expected, "child evidence or its parent pointer differs from canonical projection")
            require(count==len(records)>0 and result.fingerprint==fingerprint, "snapshot count or fingerprint mismatch")
            return result
        finally:
            db.close()
    except (OSError, sqlite3.Error, ValueError, TypeError, KeyError) as exc:
        raise CorpusError(f"invalid regulation snapshot {path}: {exc}") from exc

def build_index(corpus: Path, output: Path, *, dry_run: bool=False) -> Snapshot:
    corpus, output = Path(corpus).absolute(), Path(output).absolute()
    require(not output.resolve().is_relative_to(corpus.resolve()), "write the snapshot outside the clean corpus")
    data = read_corpus(corpus)
    if dry_run:
        return data
    try:
        for parent in reversed(output.parents):
            safe_stat(parent)
        require(output.parent.is_dir(), "snapshot output directory must already exist")
        if output.exists() or output.is_symlink():
            safe_stat(output)
            require(output.is_file(),"snapshot destination is not a file")
            try:
                if load_index(output).fingerprint == data.fingerprint:
                    return data
            except CorpusError:
                pass
        fd, name = tempfile.mkstemp(prefix=".regulations-",suffix=".tmp",dir=output.parent)
        os.close(fd)
        temp = Path(name)
        try:
            db = sqlite3.connect(temp)
            try:
                with db:
                    db.execute("CREATE TABLE snapshot (schema_version INTEGER, fingerprint TEXT, diagnostics TEXT, count INTEGER)")
                    db.execute("CREATE TABLE evidence (ordinal INTEGER PRIMARY KEY, payload TEXT NOT NULL)")
                    db.execute("CREATE TABLE child_evidence (ordinal INTEGER PRIMARY KEY, payload TEXT NOT NULL)")
                    db.execute("INSERT INTO snapshot VALUES (?,?,?,?)",(_SCHEMA,data.fingerprint,
                               canonical(data.diagnostics),len(data.records)))
                    db.executemany("INSERT INTO evidence VALUES (?,?)",
                                   ((i,canonical(asdict(r))) for i,r in enumerate(data.records)))
                    db.executemany("INSERT INTO child_evidence VALUES (?,?)",
                                   ((i,canonical(asdict(c))) for i,c in enumerate(data.children)))
            finally:
                db.close()
            require(load_index(temp) == data, "staged snapshot failed round-trip verification")
            with temp.open("r+b") as f:
                os.fsync(f.fileno())
            os.replace(temp,output)
            return data
        finally:
            temp.unlink(missing_ok=True)
    except (OSError, sqlite3.Error) as exc:
        raise CorpusError(f"snapshot was not replaced: {exc}") from exc
