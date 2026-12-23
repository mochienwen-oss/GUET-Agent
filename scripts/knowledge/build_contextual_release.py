"""Compile (never overwrite) one audited C snapshot + order-bound BGE sidecar."""
import argparse,hashlib,json,sqlite3,sys
from dataclasses import asdict
from pathlib import Path
S=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(S/'backend'))
from knowledge.regulations.ingest import canonical,read_corpus
from knowledge.regulations.contextual import assemble, SCHEMA
from knowledge.regulations.index_store import load_index
from knowledge.regulations.hybrid import write_embedding_sidecar
from knowledge.regulations.bge import model_fingerprint

CUE="4f7f12c652ce29926a38c57e7cdc3b97ca9330bc5206892f389c4195e22c8ddd"
CONFLICT="c3e057e5da30e1044f1e62443774ae428d3074cd82e98e796dc11a8cc8e0a884"
CLEAN="2eb02c99c4abfcdb96c8a855685fa7234f729e000bf70aabd5dad0235ed12263"
MATRIX="a100eb63b52edbceb0af41f642e4ce3156e7b8038e1ef549b58b475b2c9ece14"
INPUT="eab02bebfd2e3116b3e61f8b7a7c7a708083e0d4a8e02d46deb7c4b85a2aabe0"
def pin(p,sha):
    if p.resolve(strict=True)!=p or hashlib.sha256(p.read_bytes()).hexdigest()!=sha:raise ValueError("audited input changed: "+p.name)
def compile_c(root,output,matrix,model):
    import numpy as np
    corpus=read_corpus(root/'正文')
    pin(root/'contexts.json',CUE);pin(root/'source_conflicts.json',CONFLICT);pin(matrix,MATRIX)
    if corpus.fingerprint!=CLEAN or len(corpus.records)!=794:raise ValueError("public corpus mismatch")
    ctx=json.loads((root/'contexts.json').read_text('utf8'));notes=json.loads((root/'source_conflicts.json').read_text('utf8'))
    data=assemble(corpus.records,corpus.diagnostics,ctx,notes);fp=model_fingerprint(model)
    sha=lambda v:hashlib.sha256(json.dumps(v,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
    if sha([fp,'cuda','2.11.0+cu128','5.16.1',[r.section_id for r in data.records],[c.search_text for c in data.children]])!=INPUT:
        raise ValueError("vector cache does not bind the exact ordered texts and model")
    mat=np.load(matrix,allow_pickle=False)
    if mat.shape!=(794,1024) or not np.isfinite(mat).all() or not np.allclose(np.linalg.norm(mat,axis=1),1,atol=.0001):raise ValueError("invalid embeddings")
    if not output.is_absolute() or output.exists():raise ValueError("use a fresh absolute staging directory")
    output.mkdir()
    snap=output/'regulations.snapshot'
    with sqlite3.connect(snap) as db:
        db.execute("CREATE TABLE snapshot(schema_version INTEGER,fingerprint TEXT,diagnostics TEXT,count INTEGER)")
        db.execute("CREATE TABLE evidence(ordinal INTEGER PRIMARY KEY,payload TEXT NOT NULL)")
        db.execute("CREATE TABLE child_evidence(ordinal INTEGER PRIMARY KEY,payload TEXT NOT NULL)")
        db.execute("CREATE TABLE retrieval_context(id TEXT PRIMARY KEY,cue TEXT NOT NULL)")
        db.execute("CREATE TABLE source_conflict(ordinal INTEGER PRIMARY KEY,payload TEXT NOT NULL)")
        db.execute("INSERT INTO snapshot VALUES (?,?,?,?)",(SCHEMA,data.fingerprint,canonical(data.diagnostics),len(data.records)))
        for table,rows in [('evidence',data.records),('child_evidence',data.children)]:
            db.executemany("INSERT INTO "+table+" VALUES (?,?)",((i,canonical(asdict(x))) for i,x in enumerate(rows)))
        db.executemany("INSERT INTO retrieval_context VALUES (?,?)",sorted(ctx.items()))
        db.executemany("INSERT INTO source_conflict VALUES (?,?)",enumerate(map(canonical,notes)))
    if load_index(snap)!=data:raise ValueError("round-trip mismatch")
    write_embedding_sidecar(data,output/'regulations.vectors.bin',mat,model_fingerprint=fp)
    return hashlib.sha256(snap.read_bytes()).hexdigest()

if __name__=='__main__':
    ap=argparse.ArgumentParser()
    for n in ('root','output','matrix','model'):ap.add_argument(n,type=Path)
    a=ap.parse_args();print(compile_c(a.root,a.output,a.matrix,a.model))
