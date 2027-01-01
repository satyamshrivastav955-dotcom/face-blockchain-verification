"""
How sure can we be about one face when many were checked?

A verification benchmark such as LFW asks a 1:1 question: are these two photographs the same person? The
product asks a 1:N question: is this person in any of these hundred pictures? The same threshold does not
answer both. If one stranger in a thousand scores above a line, a hundred strangers are enough to put
someone above it about once in ten searches:

    P(at least one stranger crosses) = 1 - (1 - FMR) ** n

So there are two lines instead of one:

``possible``
    The engine's 1:1 threshold. Worth a look, and with many faces checked it can be chance.
``strong``
    Moves up with the number of faces checked, so that the chance of *any* stranger crossing it in the
    whole case stays at or under :data:`CASE_RISK`. Solving the line above for FMR is the Sidak correction.

Turning a false match rate into a score needs the engine's impostor distribution. Between measured points,
and beyond the last one, the scores of strangers are treated as normally distributed, which is a straight
line in normal quantiles. Beyond the last point that is an extrapolation, and :class:`Lines` says so.

What this cannot fix: a reverse image search does not return random strangers. It returns people who look
alike, and a twin beats any threshold. A strong match is a reason to ask the person, never a replacement
for asking.
"""

from __future__ import annotations

from bisect import bisect_left
from dataclasses import dataclass
from statistics import NormalDist

from ..evidence.hashing import fmt_score

__all__ = [
    "CASE_RISK",
    "CALIBRATIONS",
    "POLICY",
    "Calibration",
    "Lines",
    "calibration_for",
    "chance_of_any",
    "lines_for",
]

POLICY = "faceproof/many-faces/1"
CASE_RISK = 0.01
"""Accepted chance that at least one stranger in a whole case is called a strong match."""

LEAST_FMR = 1e-6
"""No claim goes below one stranger in a million. Real tails are fatter than the normal one, and it was not measured."""

_NORMAL = NormalDist()


@dataclass(frozen=True)
class Calibration:
    """Measured (false match rate, score) points for one engine, from the loosest to the strictest."""

    points: tuple[tuple[float, float], ...]
    pairs: int
    source: str

    @property
    def measured_to(self) -> float:
        """The smallest false match rate that was measured rather than extrapolated."""
        return self.points[-1][0]

    def score_at(self, fmr: float) -> float:
        """The score that a stranger beats with probability *fmr*."""
        z = _NORMAL.inv_cdf(1 - min(max(fmr, 1e-15), 0.5))
        (z0, s0), (z1, s1) = self._segment([p[0] for p in self._quantiles()], z)
        return s0 + (z - z0) * (s1 - s0) / (z1 - z0)

    def fmr_at(self, score: float) -> float:
        """How often a stranger beats *score*."""
        (z0, s0), (z1, s1) = self._segment([p[1] for p in self._quantiles()], score)
        return _NORMAL.cdf(-(z0 + (score - s0) * (z1 - z0) / (s1 - s0)))

    def _quantiles(self) -> list[tuple[float, float]]:
        return [(_NORMAL.inv_cdf(1 - fmr), score) for fmr, score in self.points]

    def _segment(self, axis: list[float], value: float) -> tuple[tuple[float, float], tuple[float, float]]:
        q = self._quantiles()
        i = min(max(bisect_left(axis, value), 1), len(q) - 1)
        return q[i - 1], q[i]


# Copied from docs/results/lfw_benchmark.json; tests/test_odds.py fails if the two drift apart.
_LFW = "LFW, 3,000 pairs of different people"
CALIBRATIONS: dict[str, Calibration] = {
    "opencv-yunet+sface": Calibration(((1e-2, 0.2931), (1e-3, 0.3592)), 3000, _LFW),
    "onnx-arcface-r50": Calibration(((1e-2, 0.1417), (1e-3, 0.2207)), 3000, _LFW),
    "onnx-arcface-r100": Calibration(((1e-2, 0.1578), (1e-3, 0.2508)), 3000, _LFW),
}


def calibration_for(engine: object) -> Calibration | None:
    """The calibration for an engine, or ``None`` for one that was never measured (the test stub)."""
    return CALIBRATIONS.get(str(getattr(engine, "name", "")))


def chance_of_any(fmr: float, faces: int) -> float:
    """The chance that at least one of *faces* strangers scores above a line with this false match rate."""
    return 1 - (1 - fmr) ** max(faces, 0)


@dataclass(frozen=True)
class Lines:
    """The two lines for a case in which *faces* faces were compared."""

    possible: float
    strong: float
    faces: int
    calibration: Calibration | None

    @property
    def extrapolated(self) -> bool:
        """The strong line lies beyond what was measured."""
        return self.calibration is not None and self.calibration.fmr_at(self.strong) < self.calibration.measured_to

    def standing(self, score: float) -> str:
        if score >= self.strong:
            return "strong"
        return "possible" if score >= self.possible else "none"

    def chance(self, score: float) -> float | None:
        """An upper estimate of the chance that some stranger in this case would have scored at least this high."""
        if self.calibration is None:
            return None
        return chance_of_any(max(self.calibration.fmr_at(score), LEAST_FMR), max(self.faces, 1))

    def to_json(self, score: float) -> dict[str, object]:
        """What a sealed record says about the decision. Strings, because sealed numbers are never floats."""
        chance = self.chance(score)
        return {
            "policy": POLICY,
            "standing": self.standing(score),
            "faces_compared": self.faces,
            "possible_line": fmt_score(self.possible),
            "strong_line": fmt_score(self.strong),
            "case_risk": fmt_score(CASE_RISK),
            "chance_of_a_stranger_this_close": "unknown" if chance is None else f"{chance:.6f}",
            "calibration": self.calibration.source if self.calibration else "none",
            "extrapolated": self.extrapolated,
        }


def lines_for(engine: object, faces: int, *, possible: float) -> Lines:
    """The lines for *faces* comparisons with *engine*, whose 1:1 threshold is *possible*."""
    calibration = calibration_for(engine)
    if calibration is None:
        return Lines(possible, possible, faces, None)
    fmr = 1 - (1 - CASE_RISK) ** (1 / max(faces, 1))
    return Lines(possible, max(possible, calibration.score_at(fmr)), faces, calibration)
