"""One face against many: the strong line has to hold for the whole case, not for one pair."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from src.verification.odds import CALIBRATIONS, CASE_RISK, Calibration, chance_of_any, lines_for

ROOT = Path(__file__).resolve().parent.parent
R50 = SimpleNamespace(name="onnx-arcface-r50")
RESULT_KEYS = {"opencv-yunet+sface": "opencv", "onnx-arcface-r50": "arcface-r50", "onnx-arcface-r100": "arcface-r100"}


@pytest.mark.parametrize("engine", sorted(CALIBRATIONS))
def test_the_numbers_are_the_measured_ones(engine):
    results = json.loads((ROOT / "docs/results/lfw_benchmark.json").read_text())["engines"][RESULT_KEYS[engine]]
    for fmr, score in CALIBRATIONS[engine].points:
        assert score == pytest.approx(results[f"threshold_at_far_{fmr:g}"], abs=6e-5)


@pytest.mark.parametrize("engine", sorted(CALIBRATIONS))
def test_score_and_rate_are_each_others_inverse(engine):
    c = CALIBRATIONS[engine]
    for fmr in (0.3, 1e-2, 3e-3, 1e-3, 1e-5, 1e-7):
        assert c.fmr_at(c.score_at(fmr)) == pytest.approx(fmr, rel=1e-6)
    scores = [c.score_at(f) for f in (1e-1, 1e-2, 1e-3, 1e-4, 1e-6)]
    assert scores == sorted(scores)


def test_one_in_a_thousand_is_not_rare_when_a_hundred_are_checked():
    assert chance_of_any(1e-3, 1) == pytest.approx(1e-3)
    assert chance_of_any(1e-3, 100) == pytest.approx(0.0952, abs=1e-4)


@pytest.mark.parametrize("faces", [1, 6, 100, 1000, 9_000])
@pytest.mark.parametrize("engine", sorted(CALIBRATIONS))
def test_the_strong_line_keeps_the_whole_case_under_the_accepted_risk(engine, faces):
    lines = lines_for(SimpleNamespace(name=engine), faces, possible=0.25)
    assert lines.strong >= lines.possible
    assert lines.chance(lines.strong) <= CASE_RISK * (1 + 1e-9)


def test_the_line_rises_with_the_number_of_faces_and_demotes_a_middling_score():
    few, many = lines_for(R50, 6, possible=0.25), lines_for(R50, 1000, possible=0.25)
    assert few.strong == 0.25 and many.strong > 0.33
    assert few.standing(0.27) == "strong" and many.standing(0.27) == "possible"
    assert many.standing(0.6) == "strong" and many.standing(0.2) == "none"
    assert many.extrapolated


def test_simulated_searches_stay_under_the_accepted_risk():
    """Draw whole cases of strangers from the distribution the calibration describes and count the bad ones."""
    c = Calibration(((1e-2, 2.3263), (1e-3, 3.0902)), 0, "a standard normal")
    engine = SimpleNamespace(name="simulated")
    CALIBRATIONS["simulated"] = c
    try:
        strong = lines_for(engine, 200, possible=0.0).strong
    finally:
        del CALIBRATIONS["simulated"]
    best = np.random.default_rng(3).normal(size=(20_000, 200)).max(axis=1)
    assert float((best >= strong).mean()) == pytest.approx(CASE_RISK, abs=0.003)
    # The naive line, one stranger in a thousand, calls a stranger a match in nearly one case in five.
    assert float((best >= 3.0902).mean()) > 0.15


def test_an_engine_that_was_never_measured_claims_nothing():
    lines = lines_for(SimpleNamespace(name="stub-test-only"), 40, possible=0.4)
    assert (lines.strong, lines.chance(0.9), lines.extrapolated) == (0.4, None, False)
    assert lines.to_json(0.9)["chance_of_a_stranger_this_close"] == "unknown"


def test_no_score_is_called_impossible():
    """The fitted tail says 1e-20 for a near-perfect score. Nobody has measured that, so it is not claimed."""
    lines = lines_for(R50, 100, possible=0.25)
    assert lines.chance(0.99) == pytest.approx(1e-4, rel=1e-3)


def test_what_goes_into_a_record_has_no_floats():
    out = lines_for(R50, 100, possible=0.25).to_json(0.31)
    assert not any(isinstance(v, float) for v in out.values())
    assert out["standing"] == "strong" and out["faces_compared"] == 100


def test_beyond_what_was_measured_the_risk_is_reported_not_hidden():
    """No score is called rarer than 1 in a million, so with 50,000 faces the 1% promise cannot be kept, and says so."""
    lines = lines_for(SimpleNamespace(name="onnx-arcface-r50"), 50_000, possible=0.25)
    assert lines.chance(lines.strong) == pytest.approx(0.0488, abs=1e-3) and lines.extrapolated
