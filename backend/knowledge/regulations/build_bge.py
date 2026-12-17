"""Offline build: verified regulations snapshot + pinned local BGE -> vector sidecar."""
import argparse
import json
from pathlib import Path
import sys
from time import monotonic

from .bge import DIMENSIONS, LocalBGE
from .hybrid import load_hybrid_index, write_embedding_sidecar
from .index_store import load_index


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('snapshot', type=Path)
    parser.add_argument('model', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--device', choices=('cpu', 'cuda'), default='cpu')
    parser.add_argument('--batch', type=int, choices=range(1, 25), default=8)
    args = parser.parse_args()
    start = monotonic()
    snapshot = load_index(args.snapshot)
    if args.output.exists() or args.output.is_symlink():
        parser.error('output already exists; choose a new verified artifact path')
    encoder = LocalBGE(args.model, args.device)
    if not snapshot.children:
        parser.error('snapshot has no searchable children')
    observed_max = 0

    def vectors():
        nonlocal observed_max
        for i in range(0, len(snapshot.children), args.batch):
            batch = [row.search_text for row in snapshot.children[i:i + args.batch]]
            lengths = [len(ids) for ids in encoder.tokenizer(batch, truncation=False)['input_ids']]
            observed_max = max(observed_max, *lengths)
            for row in encoder.encode(batch):
                yield row
            if i == 0 or i % (args.batch * 16) == 0:
                print(f'BGE encoded {i + len(batch)}/{len(snapshot.children)}', file=sys.stderr, flush=True)

    write_embedding_sidecar(snapshot, args.output, vectors(), model_fingerprint=encoder.fingerprint)
    hybrid = load_hybrid_index(snapshot, args.output, encoder.embed_query,
                               model_fingerprint=encoder.fingerprint)
    print(json.dumps({'snapshot': snapshot.fingerprint, 'model': encoder.fingerprint,
                      'children': len(snapshot.children), 'device': args.device,
                      'dimension': DIMENSIONS, 'max_input_tokens': observed_max,
                      'seconds': round(monotonic() - start, 2)}))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
