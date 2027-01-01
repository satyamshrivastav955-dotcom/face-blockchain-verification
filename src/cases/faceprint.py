"""The face vector as a drawing: the same face gives almost the same rings, another face gives other rings."""

from __future__ import annotations

from functools import lru_cache

import numpy as np

__all__ = ["FOLD", "HARMONICS", "RINGS", "faceprint"]

RINGS = 32
HARMONICS = 8  # waves per ring, each with a cosine and a sine part
FOLD = 5  # every wave repeats five times around, which is what makes it look like a seal


@lru_cache(maxsize=4)
def _rotation(size: int) -> np.ndarray:
    """One fixed set of axes per vector size. It spreads every number over the whole drawing and keeps all angles,
    so two drawings are exactly as alike as the two vectors are, also when there are more weights than numbers."""
    return np.linalg.qr(np.random.default_rng(size).normal(size=(RINGS * HARMONICS * 2, size)))[0]


def faceprint(embedding: np.ndarray) -> list[list[float]]:
    """The vector as :data:`RINGS` rings of ``2 * HARMONICS`` weights.

    As sensitive as the vector itself, because it can be turned back into it: it goes to the page on this
    computer and is never stored, exported or sent."""
    vector = np.asarray(embedding, dtype=np.float64).ravel()
    vector = vector / (np.linalg.norm(vector) or 1.0)
    turned = (_rotation(vector.size) @ vector).reshape(RINGS, HARMONICS * 2)
    return [[round(float(v), 4) for v in ring] for ring in turned]
