#!/usr/bin/env python3
"""Debug script for WAD tree synchronization verification."""

import hashlib
from pathlib import Path


def hashes(d):
    h = {}
    for f in sorted(Path(d).rglob('*')):
        if f.is_file():
            rel = str(f.relative_to(d))
            h[rel] = hashlib.sha256(f.read_bytes()).hexdigest()
    return h


def main():
    print("=== WAD Tree Debug ===")
    c = hashes('config/wads')
    p = hashes('src/omega/config_data/wads')
    print('config files:', len(c))
    print('packaged files:', len(p))
    print('only in config:', set(c.keys()) - set(p.keys()))
    print('only in packaged:', set(p.keys()) - set(c.keys()))
    diff = {k for k in c.keys() & p.keys() if c[k] != p[k]}
    print('different content:', diff)
    if diff:
        for f in sorted(diff):
            print(f'  {f}: config={c[f][:16]}... packaged={p[f][:16]}...')
    return 0 if not diff else 1


if __name__ == '__main__':
    exit(main())
