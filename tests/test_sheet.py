"""The pixel test behind the camera check: a flat sheet seen twice fits itself, a head does not."""

from __future__ import annotations

import cv2
import numpy as np
import pytest

from src.cases.presence import SOLID
from src.cases.sheet import sheet_fit

SIZE = 560
V, U = np.mgrid[-1.7 : 1.7 : SIZE * 1j, -1.25 : 1.25 : SIZE * 1j]
POINTS = np.array([[-0.48, -0.5], [0.48, -0.5], [0, 0.22], [-0.30, 0.55], [0.30, 0.55]])


def depth() -> np.ndarray:
    """A generic head: an egg with a nose and eye sockets. One unit is the distance from the eyes to the mouth."""
    egg = 1.3 * np.sqrt(np.clip(1 - (U / 1.25) ** 2 - (V / 1.75) ** 2, 0, 1))
    along = np.where(V < 0.28, np.clip((V + 0.55) / 0.83, 0, 1), np.exp(-(((V - 0.28) / 0.12) ** 2)))
    nose = 0.36 * np.exp(-((U / 0.17) ** 2)) * along
    sockets = sum(0.10 * np.exp(-(((U - s) / 0.22) ** 2) - ((V + 0.5) / 0.15) ** 2) for s in (-0.48, 0.48))
    return egg + nose - sockets


def paint(seed: int) -> np.ndarray:
    """A drawn face: brows, eyes, nostrils, a mouth and uneven skin."""
    rng, skin = np.random.default_rng(seed), np.full((SIZE, SIZE), 165, np.float32)
    for cells, strength in ((6, 10), (16, 7), (50, 5), (140, 4)):
        patch = rng.normal(size=(cells, cells)).astype(np.float32)
        skin += strength * cv2.resize(patch, (SIZE, SIZE), interpolation=cv2.INTER_CUBIC)

    def at(x: float, y: float) -> tuple[int, int]:
        return int((x + 1.25) / 2.5 * SIZE), int((y + 1.7) / 3.4 * SIZE)

    for s in (-1, 1):
        cv2.ellipse(skin, at(s * 0.48, -0.5), (37, 14), 0, 0, 360, 215, -1)
        cv2.circle(skin, at(s * 0.48, -0.5), 13, 40, -1)
        cv2.ellipse(skin, at(s * 0.48, -0.74), (50, 8), s * 6, 0, 360, 70, -1)
        cv2.ellipse(skin, at(s * 0.10, 0.34), (10, 6), 0, 0, 360, 80, -1)
    cv2.ellipse(skin, at(0, 0.55), (64, 16), 0, 0, 360, 105, -1)
    cv2.ellipse(skin, at(0, 0.55), (64, 3), 0, 0, 360, 60, -1)
    skin[V < -1.2] = 60
    return np.clip(skin, 0, 255)


def look(z: np.ndarray, skin: np.ndarray, aside: float, back: float, *, size=60.0, blur=1.0, noise=4.0, light=0.0):
    """A 640 by 480 camera picture of a surface with this depth, and where its five points are."""
    a, b = np.radians([aside, back])
    turn = np.array([[np.cos(a), 0, np.sin(a)], [0, 1, 0], [-np.sin(a), 0, np.cos(a)]])
    tip = np.array([[1, 0, 0], [0, np.cos(b), -np.sin(b)], [0, np.sin(b), np.cos(b)]])
    neck, away, rng = np.array([0, 0.9, -0.3]), 9.0, np.random.default_rng(7)

    def seen(points: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        moved = (points - neck) @ (tip @ turn).T + neck
        return moved[:, :2] * (size * away / (away - moved[:, 2:3])) + (320, 240), moved

    where, moved = seen(np.stack([U, V, z], -1).reshape(-1, 3))
    order = np.argsort(moved[:, 2])  # nearer points are drawn last
    order = order[((U / 1.25) ** 2 + (V / 1.75) ** 2 < 1).ravel()[order]]
    x, y = np.round(where[order]).astype(int).T
    frame = np.full((480, 640), 110, np.float32)
    inside = (x >= 0) & (x < 640) & (y >= 0) & (y < 480)
    frame[y[inside], x[inside]] = (skin.ravel() * np.clip(1 + light * moved[:, 0], 0.4, 1.6))[order][inside]
    frame = cv2.GaussianBlur(frame, (0, 0), blur) + rng.normal(size=frame.shape) * noise
    heights = [z[np.abs(V[:, 0] - y).argmin(), np.abs(U[0] - x).argmin()] for x, y in POINTS]
    spots, _ = seen(np.c_[POINTS, heights])
    return np.clip(frame, 0, 255).astype(np.uint8), spots + rng.normal(size=spots.shape)


@pytest.mark.parametrize(("size", "blur", "light"), [(45, 0.8, 0.0), (45, 1.6, 0.25), (75, 1.0, 0.25), (75, 2.0, 0.0)])
def test_a_head_that_turns_is_solid_and_a_print_of_it_is_flat(size, blur, light):
    head, print_of_it = depth(), np.full((SIZE, SIZE), 0.9)
    for seed in range(2):
        skin = paint(seed)
        kw = {"size": size, "blur": blur, "light": light}
        ahead, sheet = look(head, skin, 0, 0, **kw), look(print_of_it, skin, 0, 0, **kw)
        for aside in (-32, -27, 25, 30):
            assert SOLID[0] <= sheet_fit(*ahead, *look(head, skin, aside, 3, **kw)) <= SOLID[1], aside
            assert sheet_fit(*sheet, *look(print_of_it, skin, aside, 3, **kw)) > SOLID[1] + 0.03, aside


def test_a_picture_with_nothing_in_it_proves_nothing():
    empty, points = np.full((480, 640, 3), 90, np.uint8), POINTS * 60 + (320, 240)
    assert not SOLID[0] <= sheet_fit(empty, points, empty, points) <= SOLID[1]
    on_a_line = [(x, 100) for x in (0, 10, 20, 30, 40)]
    assert sheet_fit(empty, on_a_line, empty, points) == -1.0
