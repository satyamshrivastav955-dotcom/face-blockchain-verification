"""
Do two views of a face fit one flat sheet?

:mod:`.presence` measures a turn from five points that a face detector reports. A detector has learned what faces
look like, so a strongly tilted photograph can make it report a nose that moved. This module asks the pixels
instead. Between two views of a photograph the whole face moves the way a sheet of paper does, which is one
projective map. Between two views of a head it does not: the nose, the cheeks and the brow lie at different depths.

:func:`sheet_fit` looks for the projective map that lays the second view best over the first and returns how well
they then agree: the correlation of the two pictures after local contrast has been evened out, so that light does
not count. ``scripts/evaluate_camera_check.py`` measures it on tilted prints. Heads were only simulated.
"""

from __future__ import annotations

from collections.abc import Sequence

import cv2
import numpy as np

__all__ = ["sheet_fit"]

SIDE = 96
# Where the eyes and the corners of the mouth go in the crop. The nose is left out: it is what may have moved.
_CORNERS = np.array([[0.30, 0.36], [0.70, 0.36], [0.34, 0.80], [0.66, 0.80]], np.float32) * SIDE
_CENTRE = (SIDE // 2, int(SIDE * 0.56))
_FACE = cv2.ellipse(np.zeros((SIDE, SIDE), np.uint8), _CENTRE, (int(SIDE * 0.40), int(SIDE * 0.42)), 0, 0, 360, 255, -1)
# The points can be off by a lot on a tilted print, so the search starts from several stretched versions.
_STRETCH = ((1, 1), (0.8, 1), (1.25, 1), (1, 0.8), (1, 1.25), (0.8, 0.8), (1.25, 1.25))
_COARSE = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 25, 1e-4)
_FINE = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 40, 1e-4)
_CERTAIN = 0.9


def _face(image: np.ndarray, landmarks: Sequence[Sequence[float]]) -> np.ndarray | None:
    points = np.asarray(landmarks, np.float32)[[0, 1, 3, 4]]
    to_crop, _ = cv2.estimateAffine2D(points, _CORNERS)
    if to_crop is None:
        return None
    grey = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim == 3 else image
    crop = cv2.GaussianBlur(cv2.warpAffine(grey, to_crop, (SIDE, SIDE)).astype(np.float32), (0, 0), 1)
    detail = np.asarray(crop - cv2.GaussianBlur(crop, (0, 0), 6), np.float32)
    spread = cv2.GaussianBlur(np.square(detail), (0, 0), 6)
    return np.asarray(detail / np.sqrt(spread + 4.0), np.float32)


def _start(across: float, down: float) -> np.ndarray:
    x, y = _CENTRE
    return np.array([[across, 0, x - across * x], [0, down, y - down * y]], np.float32)


def sheet_fit(
    first: np.ndarray,
    first_points: Sequence[Sequence[float]],
    second: np.ndarray,
    second_points: Sequence[Sequence[float]],
) -> float:
    """1.0 when the two faces are one sheet seen twice, lower for a solid head, and -1.0 when nothing lined up."""
    a, b = _face(first, first_points), _face(second, second_points)
    if a is None or b is None:
        return -1.0
    rough_a, rough_b = (np.asarray(cv2.GaussianBlur(x, (0, 0), 3)) for x in (a, b))
    sharp_a, sharp_b = (np.asarray(cv2.GaussianBlur(x, (0, 0), 1)) for x in (a, b))
    inside, best = _FACE > 0, -1.0
    for stretch in _STRETCH:
        try:
            _, affine = cv2.findTransformECC(rough_a, rough_b, _start(*stretch), cv2.MOTION_AFFINE, _COARSE, _FACE, 1)
            begin = np.vstack([affine, [0, 0, 1]]).astype(np.float32)
            _, whole = cv2.findTransformECC(sharp_a, sharp_b, begin, cv2.MOTION_HOMOGRAPHY, _FINE, _FACE, 1)
        except cv2.error:  # it did not settle from this start
            continue
        how = cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP
        laid = np.asarray(cv2.warpPerspective(sharp_b, np.asarray(whole), (SIDE, SIDE), flags=how))
        fit = float(np.corrcoef(sharp_a[inside].astype(np.float64), laid[inside].astype(np.float64))[0, 1])
        best = max(best, fit) if np.isfinite(fit) else best
        if best >= _CERTAIN:
            break
    return best
