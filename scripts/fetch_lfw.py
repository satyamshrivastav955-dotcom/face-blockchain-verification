#!/usr/bin/env python3
"""
Download the LFW photographs the benchmarks use:  python scripts/fetch_lfw.py

Labeled Faces in the Wild is a public research dataset (about 200 MB). scikit-learn's loader fetches it,
checks it against pinned SHA-256 digests and unpacks it to eval_data/lfw_home/, where
scripts/benchmark_face.py and scripts/evaluate_provenance.py look for it. The images are git-ignored:
do not redistribute them. Needs: pip install scikit-learn pillow
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main() -> int:
    ap = argparse.ArgumentParser(description="Download the LFW research dataset (about 200 MB).")
    ap.add_argument("--data-home", type=Path, default=ROOT / "eval_data")
    home = ap.parse_args().data_home
    images, pairs = home / "lfw_home" / "lfw", home / "lfw_home" / "pairs.txt"
    if not (images.is_dir() and pairs.is_file()):
        try:
            from sklearn.datasets import fetch_lfw_pairs
        except ImportError:
            print("this needs scikit-learn: pip install scikit-learn pillow", file=sys.stderr)
            return 1
        # funneled=False: the original photographs. The benchmarks do their own alignment.
        fetch_lfw_pairs(subset="10_folds", funneled=False, data_home=str(home))
    print(f"{sum(1 for _ in images.rglob('*.jpg'))} photographs in {images}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
