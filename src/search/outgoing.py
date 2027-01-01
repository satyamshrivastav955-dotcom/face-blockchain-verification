"""The one copy of the photograph that may leave this computer."""

from __future__ import annotations

import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import cv2
import numpy as np

from .base import SearchError

__all__ = ["MAX_BYTES", "MAX_SIDE", "clean_copy"]

MAX_SIDE = 1600  # plenty for a search engine; there is no reason to hand out the full photograph
MAX_BYTES = 480_000  # SerpApi takes pictures up to 500 KB


def _encode(image: np.ndarray) -> bytes:
    """As good a JPEG as fits. Quality goes first, then size: a search engine works on a small picture anyway."""
    while True:
        for quality in (92, 84, 76, 66):
            ok, data = cv2.imencode(".jpg", image, [int(cv2.IMWRITE_JPEG_QUALITY), quality])
            if not ok:
                raise SearchError("the photo could not be encoded")
            if data.size <= MAX_BYTES:
                return data.tobytes()
        image = cv2.resize(image, None, fx=0.8, fy=0.8, interpolation=cv2.INTER_AREA)


@contextmanager
def clean_copy(image: np.ndarray) -> Iterator[Path]:
    """A temporary copy of the photograph that is safe to hand to a third party.

    Encoded again from the pixels, so the location, the camera and everything else in the original's metadata
    stay here, and named ``photo.jpg``, because file names say more than people think.
    """
    scale = min(1.0, MAX_SIDE / max(image.shape[:2]))
    if scale < 1.0:
        image = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    with tempfile.TemporaryDirectory(prefix="faceproof-search-") as folder:
        path = Path(folder) / "photo.jpg"
        path.write_bytes(_encode(image))
        yield path
