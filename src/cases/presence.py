"""
Is the person in the photograph sitting at the camera?

A tool that finds a face on the web is a tool for finding strangers, unless it only looks for the person
who is using it. So the web search runs only after this check: the camera has to see the face on file, and
that face has to turn the way it is asked to, in an order drawn at random when the check starts.

Why a held-up photograph fails
------------------------------
The turn is not measured from the angle of the face but from *parallax*: the nose stands in front of the
plane through the eyes and the mouth, so it slides across that plane when a head turns. :func:`pose`
writes the nose as ``mouth + a * (one eye - mouth) + b * (other eye - mouth)``. Tilting, turning or moving a
flat picture in front of a camera is close to an affine map, and an affine map leaves ``a`` and ``b`` as
they are. Only something with depth can change them.

That is the geometry. The five points come from a face detector, and a detector is not geometry: it has learned
what faces look like, so between two steep tilts of the same print it can report a nose that moved. Three things
answer that. The starting pose must have the proportions of a face seen from the front, and a turn must keep them.
Every order has a turn to each side in it. And a turn to the side only counts when the pixels agree that this is
not one flat sheet seen twice (:mod:`.sheet`). Nods are too shallow for that last test; they are there to make
the order hard to guess.

``scripts/evaluate_camera_check.py`` tries every pair of tilts, and BENCHMARKS.md has the result.

Why a recording fails, mostly
-----------------------------
There are 62 orders, one is drawn at random, a wrong turn starts over with a new one, and there are few attempts.

What this does not stop
-----------------------
A live face swap fed in through a virtual camera, or anyone who edits this file: it is open source and runs
on their own computer. It makes the honest path the easy one. It is not a border control.
"""

from __future__ import annotations

import secrets
import time
from collections.abc import Callable, Sequence
from dataclasses import asdict, astuple, dataclass
from itertools import pairwise, product
from typing import Any

import numpy as np

from ..vision.face_detector import Face, cosine_similarity
from .sheet import sheet_fit

__all__ = ["LiveCheck", "Pose", "Progress", "TURNS", "looks_ahead", "pose", "turn_between"]

TURNS = ("left", "right", "up", "down")
SIDEWAYS = ("left", "right")
STEPS = 4
ORDERS = tuple(
    order
    for order in product(TURNS, repeat=STEPS)
    if set(SIDEWAYS) <= set(order) and all(a != b for a, b in pairwise(order))
)
ATTEMPTS = 4
YAW_TURN = 0.36  # a head turned about 23 degrees
NOD_TURN = 0.12  # a head tipped about 16 degrees
KEEPS_SIZE = (0.85, 1.20)  # eye distance and eye-to-mouth distance during a turn, relative to looking ahead
MAX_SKEW = 0.20  # cosine of the angle between the line of the eyes and the middle of the face
FRONT = (0.75, 1.35)  # eye distance over eye-to-mouth distance of a face seen from the front
FRONT_SKEW = 0.12
SOLID = (0.40, 0.85)  # sheet_fit of a head at a turn to the side. Above is flat, below nothing lined up
YAW_REST, NOD_REST = 0.15, 0.06  # how close to the starting pose counts as looking ahead again
YAW_AHEAD = 0.20  # the starting pose itself has to face the camera
HOLD = 2  # frames a pose must be held; one frame can be a bad landmark
SECONDS_PER_TURN = 9.0
MAX_GAP = 1.6  # seconds without a usable frame: long enough to swap what is in front of the camera
MISMATCHES = 12  # frames of somebody else before giving up


@dataclass(frozen=True)
class Pose:
    """Where the nose is in the plane of the eyes and mouth, and the size and shape of that plane.

    Zero yaw is straight ahead. Positive yaw: the nose moved to the image's right, so the person turned to
    their own left. Higher nod: the person looked up. Neither has a unit.
    """

    yaw: float
    nod: float
    eyes: float
    height: float
    skew: float


def pose(landmarks: Sequence[Sequence[float]]) -> Pose | None:
    """``None`` when the points do not span a plane."""
    left, right, nose, m1, m2 = (np.asarray(p, dtype=np.float64) for p in landmarks)
    mouth, between = (m1 + m2) / 2, (left + right) / 2
    basis = np.column_stack([right - mouth, left - mouth])
    size = float(np.abs(basis).max())
    if size <= 0 or abs(np.linalg.det(basis)) < 0.02 * size * size:
        return None
    a, b = np.linalg.solve(basis, nose - mouth)
    across, down = right - left, mouth - between
    eyes, height = float(np.linalg.norm(across)), float(np.linalg.norm(down))
    return Pose(float(a - b), float(a + b), eyes, height, abs(float(across @ down)) / (eyes * height))


def looks_ahead(seen: Pose) -> bool:
    """Straight enough to measure turns from, and not a photograph that is already tilted."""
    return (
        abs(seen.yaw) < YAW_AHEAD
        and seen.skew < FRONT_SKEW
        and FRONT[0] * seen.height <= seen.eyes <= FRONT[1] * seen.height
    )


def turn_between(rest: Pose, seen: Pose) -> tuple[str, bool]:
    """The turn from *rest* to *seen*, or "" for none. The flag: far enough, but not with the shape of a head."""
    yaw, nod = (seen.yaw - rest.yaw) / YAW_TURN, (seen.nod - rest.nod) / NOD_TURN
    if max(abs(yaw), abs(nod)) < 1:
        return "", False
    low, high = KEEPS_SIZE
    sizes = (seen.eyes / rest.eyes, seen.height / rest.height)
    if seen.skew > MAX_SKEW or not all(low <= s <= high for s in sizes):
        return "", True
    if abs(yaw) >= abs(nod):
        return ("left" if yaw > 0 else "right"), False
    return ("up" if nod > 0 else "down"), False


@dataclass
class Progress:
    """What to show the person after one frame."""

    state: str  # centre, turn, passed or failed
    ask: str = ""  # the turn wanted now
    done: int = 0
    total: int = STEPS
    hint: str = ""
    restarted: bool = False
    yaw: float = 0.0  # how far into a turn, -1..1 and beyond; for drawing only
    nod: float = 0.0

    def to_json(self) -> dict[str, Any]:
        return asdict(self)


class LiveCheck:
    """One check against one face on file. Feed it frames with :meth:`see` until it passes or fails."""

    def __init__(
        self,
        on_file: np.ndarray,
        *,
        threshold: float,
        turned_threshold: float | None = None,
        choose: Callable[[Sequence[tuple[str, ...]]], Sequence[str]] = secrets.choice,
        fit: Callable[..., float] = sheet_fit,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.on_file = on_file
        self.threshold = threshold
        # A turned head scores lower against a frontal photograph, so between turns the bar is lower.
        # Every return to the middle is held to the full threshold again.
        self.turned_threshold = threshold * 0.8 if turned_threshold is None else turned_threshold
        self._choose = choose
        self._fit = fit
        self._clock = clock
        self.attempt = 0
        self.mismatches = 0
        self.state = "centre"
        self._begin()

    # -- state ---------------------------------------------------------------

    def _begin(self) -> None:
        self.attempt += 1
        self.turns = list(self._choose(ORDERS))
        self.done = 0
        self.rest: Pose | None = None
        self._rest_view: tuple[Any, Sequence[Sequence[float]]] = (None, ())
        self._ahead: list[Pose] = []
        self._held: list[str] = []
        self._box: tuple[int, int, int, int] | None = None
        self._last_seen = self._asked_at = self._clock()
        self.state = "centre"

    def _again(self, why: str) -> Progress:
        """Start over with a new order, so that trying every turn in one recording does not work."""
        if self.attempt >= ATTEMPTS:
            self.state = "failed"
            return Progress("failed", hint=why)
        untouched = self.done == 0 and self.rest is None
        if untouched:
            self.attempt -= 1  # nothing had been asked yet, so nothing was learned by the other side
        self._begin()
        return Progress("centre", hint=why, restarted=not untouched)

    def _now(self, hint: str = "", yaw: float = 0.0, nod: float = 0.0) -> Progress:
        ask = self.turns[self.done] if self.state == "turn" else ""
        return Progress(self.state, ask, self.done, hint=hint, yaw=round(yaw, 3), nod=round(nod, 3))

    # -- one frame -------------------------------------------------------------

    def see(self, faces: Sequence[Face], image: np.ndarray | None) -> Progress:
        """One camera frame and the faces that were found in it."""
        progress = self._see(faces, image)
        if progress.state in ("passed", "failed"):
            self._rest_view = (None, ())  # nothing of the camera outlives the check
        return progress

    def _see(self, faces: Sequence[Face], image: np.ndarray | None) -> Progress:
        if self.state in ("passed", "failed"):
            return self._now()
        now = self._clock()
        gap, usable = now - self._last_seen, [f for f in faces if f.embedding is not None]
        if len(usable) != 1:
            if usable:
                return self._again("Only you should be in the picture.")
            if gap > MAX_GAP and self.rest is not None:
                return self._again("Your face went out of view, so this starts again.")
            return self._now("Put your face in the frame.")
        face = usable[0]
        angles = pose(face.landmarks)
        if angles is None:
            return self._now("Hold still for a moment.")
        if self.rest is not None and (gap > MAX_GAP or not self._same_place(face)):
            return self._again("The picture jumped, so this starts again.")
        self._last_seen, self._box = now, face.bbox

        assert face.embedding is not None
        score = cosine_similarity(self.on_file, face.embedding)
        if score < (self.threshold if self.state == "centre" else self.turned_threshold):
            self.mismatches += 1
            if self.mismatches >= MISMATCHES:
                self.state = "failed"
                return Progress("failed", hint="This is not the face on file.")
            return self._now("Look straight at the camera, in even light.")
        self.mismatches = max(0, self.mismatches - 1)
        view = (image, face.landmarks)
        return self._centre(angles, view) if self.state == "centre" else self._turn(angles, view, now)

    def _same_place(self, face: Face) -> bool:
        """The face overlaps where it was a moment ago. Swapping what is held up moves it."""
        if self._box is None:
            return True
        ax, ay, aw, ah = self._box
        bx, by, bw, bh = face.bbox
        w = min(ax + aw, bx + bw) - max(ax, bx)
        h = min(ay + ah, by + bh) - max(ay, by)
        shared = max(w, 0) * max(h, 0)
        return shared >= 0.2 * (aw * ah + bw * bh - shared)

    def _centre(self, now: Pose, view: tuple[Any, Sequence[Sequence[float]]]) -> Progress:
        if self.rest is None:
            ahead = looks_ahead(now)
        else:
            ahead = abs(now.yaw - self.rest.yaw) < YAW_REST and abs(now.nod - self.rest.nod) < NOD_REST
        self._ahead = [*self._ahead, now] if ahead else []
        if len(self._ahead) < (HOLD + 1 if self.rest is None else HOLD):
            return self._now("" if ahead else "Look straight at the camera.")
        # Every turn is measured from the look ahead just before it, so drifting closer or further is fine.
        self.rest = Pose(*(sum(v) / len(self._ahead) for v in zip(*map(astuple, self._ahead), strict=True)))
        self._rest_view = view
        self._ahead, self._held = [], []
        self.state = "passed" if self.done == STEPS else "turn"
        self._asked_at = self._clock()
        return self._now()

    def _turn(self, seen: Pose, view: tuple[Any, Sequence[Sequence[float]]], now: float) -> Progress:
        assert self.rest is not None
        yaw, nod = (seen.yaw - self.rest.yaw) / YAW_TURN, (seen.nod - self.rest.nod) / NOD_TURN
        facing, out_of_shape = turn_between(self.rest, seen)
        hint = "A little less, and stay at the same distance." if out_of_shape else ""
        self._held = [*self._held, facing] if facing and (not self._held or self._held[-1] == facing) else [facing]
        if facing and len(self._held) >= HOLD:
            if facing != self.turns[self.done]:
                return self._again("That was a different turn, so this starts again.")
            fit = self._fit(*self._rest_view, *view) if facing in SIDEWAYS else sum(SOLID) / 2
            if SOLID[0] <= fit <= SOLID[1]:
                self.done += 1
                self._held = []
                self.state = "centre"
                return self._now(yaw=yaw, nod=nod)
            hint = "Turn your head a little further." if fit > SOLID[1] else "A little less, and hold still."
        if now - self._asked_at > SECONDS_PER_TURN:
            return self._again("That took too long, so this starts again.")
        return self._now(hint, yaw, nod)
