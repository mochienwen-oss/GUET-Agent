"""Offline commands: verify CORPUS, build CORPUS OUTPUT [--dry-run], verify-index INDEX."""
import argparse
import json
from pathlib import Path
import sys
from .contracts import CorpusError
from .ingest import read_corpus
from .index_store import build_index, load_index

def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("verify").add_argument("corpus",type=Path)
    sub.add_parser("verify-index").add_argument("index",type=Path)
    build = sub.add_parser("build")
    build.add_argument("corpus",type=Path)
    build.add_argument("output",type=Path)
    build.add_argument("--dry-run",action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.command=="verify":
            s = read_corpus(args.corpus)
        elif args.command=="verify-index":
            s = load_index(args.index)
        else:
            s = build_index(args.corpus,args.output,dry_run=args.dry_run)
    except CorpusError as exc:
        print(str(exc),file=sys.stderr)
        return 2
    print(json.dumps(dict(fingerprint=s.fingerprint,
                          documents=len({r.version_id for r in s.records}),
                          sections=len(s.records),
                          children=len(s.children),
                          projections=sum(len(r.projections) for r in s.records),
                          diagnostics=s.diagnostics)))
    return 0

if __name__=="__main__":
    raise SystemExit(main())
