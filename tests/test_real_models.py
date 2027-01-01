"""
Checks that use the REAL YuNet/SFace weights when they are present in models/.

Skipped (with the reason shown) when the weights have not been downloaded, so the
suite stays hermetic. They cover model integrity, loading and numerical behaviour,
and the built-in example: a public-domain portrait of Grace Hopper and pictures made
from it. One person is a smoke test; recognition accuracy is measured in BENCHMARKS.md.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import numpy as np
import pytest

from src.vision.face_detector import (
    DET_MODEL_FILE,
    MODEL_SHA256,
    MODEL_SIZE,
    REC_MODEL_FILE,
    OpenCVFaceEngine,
    cosine_similarity,
)

from conftest import make_blob

MODELS = Path(__file__).resolve().parent.parent / "models"
pytestmark = pytest.mark.skipif(
    not all((MODELS / f).is_file() for f in (DET_MODEL_FILE, REC_MODEL_FILE)),
    reason="model weights not downloaded (python scripts/fetch_models.py)",
)


@pytest.fixture(scope="module")
def engine():
    return OpenCVFaceEngine(MODELS)


def test_weights_match_the_pinned_official_checksums():
    for name in (DET_MODEL_FILE, REC_MODEL_FILE):
        data = (MODELS / name).read_bytes()
        assert len(data) == MODEL_SIZE[name]
        assert hashlib.sha256(data).hexdigest() == MODEL_SHA256[name]


def test_model_versions_report_the_loaded_file_hashes(engine):
    versions = engine.model_versions()
    assert versions["detector_sha256"] == MODEL_SHA256[DET_MODEL_FILE]
    assert versions["recognizer_sha256"] == MODEL_SHA256[REC_MODEL_FILE]


def test_sface_embedding_shape_and_numerical_behaviour(engine):
    """Run the real recogniser on a 112x112 input and check the vector's properties."""
    import cv2

    aligned = cv2.resize(make_blob(256), (112, 112))
    vec = np.asarray(engine.recognizer.feature(aligned), dtype=np.float32).ravel()
    assert vec.shape == (128,) and np.isfinite(vec).all()
    assert cosine_similarity(vec, vec) == pytest.approx(1.0, abs=1e-6)
    # deterministic on repeated calls
    again = np.asarray(engine.recognizer.feature(aligned), dtype=np.float32).ravel()
    assert np.allclose(vec, again, atol=1e-6)
    # a different input gives a different vector
    other = np.asarray(engine.recognizer.feature(cv2.flip(aligned, 0) // 2), dtype=np.float32).ravel()
    assert cosine_similarity(vec, other) < 1.0 - 1e-6


def test_no_face_in_a_synthetic_image(engine):
    assert engine.analyze(make_blob(256)) == []


def test_empty_and_degenerate_inputs_do_not_crash(engine):
    assert engine.analyze(np.zeros((0, 0, 3), dtype=np.uint8)) == []
    assert engine.analyze(np.zeros((8, 8, 3), dtype=np.uint8)) == []
    assert engine.analyze(None) == []


def test_register_with_real_engine_and_no_face_fails_cleanly(settings, query_image, capsys, monkeypatch):
    import src.pipeline as pipeline
    from src.ui import Console

    # real models from the repo's models/, outputs in the tmp project root
    monkeypatch.setattr(pipeline, "build_engine", lambda *a, **k: OpenCVFaceEngine(MODELS))
    code = pipeline.run_register(
        settings,
        query_image,
        provider_name="local_fixture",
        engine_name="opencv",
        allow_offline_stub=True,
        dry_run=True,
        console=Console(force_ascii=True),
    )
    assert code == pipeline.EXIT_ERROR
    assert "no face detected" in capsys.readouterr().out


# -- the built-in example, with whatever engines are here -----------------------------------------


@pytest.fixture(scope="module", params=["opencv", "arcface-r50"])
def any_engine(request):
    from src.config import Settings
    from src.pipeline import build_engine
    from src.vision.onnx_engine import available_engines

    if request.param != "opencv" and request.param not in available_engines(MODELS):
        pytest.skip(f"{request.param} is not installed")
    return build_engine(request.param, Settings(models_path=MODELS))


def test_the_example_comes_out_as_it_should(any_engine, tmp_path):
    from src.cases import CaseService
    from src.config import Settings
    from src.library import LibraryService

    settings = Settings(root=tmp_path, models_path=MODELS)
    desk = CaseService(settings, LibraryService(settings), engine_factory=lambda: any_engine)
    case = desk.open_example()
    desk.start_search(case, may_search=False)
    desk._searches.shutdown(wait=True)
    assert case.search.state == "done", case.search.message
    found = {e["page_url"][-1]: e for e in desk.view(case)["exhibits"]}
    assert [found[k]["outcome"] in ("same_face", "same_photo") for k in "123456"] == [
        True,
        False,
        True,
        False,
        True,
        True,
    ]
    assert found["2"]["outcome"] == "different_face" and found["4"]["outcome"] == "no_face"
    # Nobody else in it comes near the line, and nothing of hers is near it from above.
    line = desk.view(case)["lines"]["strong"]
    assert found["2"]["score"] < line - 0.15 and min(found[k]["score"] for k in "1356") > line + 0.15


def _held_up(photo: np.ndarray, sideways: float, back: float, distance: float = 2.6) -> np.ndarray:
    """What a camera sees of a printed photograph turned by these angles, in degrees."""
    import cv2

    h, w = photo.shape[:2]
    corners = np.array([[-w / 2, -h / 2, 0], [w / 2, -h / 2, 0], [w / 2, h / 2, 0], [-w / 2, h / 2, 0]]) / max(w, h)
    y, x = np.radians(sideways), np.radians(back)
    turn = np.array([[np.cos(y), 0, np.sin(y)], [0, 1, 0], [-np.sin(y), 0, np.cos(y)]])
    tip = np.array([[1, 0, 0], [0, np.cos(x), -np.sin(x)], [0, np.sin(x), np.cos(x)]])
    seen = corners @ (tip @ turn).T
    focal = 900.0
    flat = seen[:, :2] / (seen[:, 2:] + distance) * focal + (320, 240)
    source = np.array([[0, 0], [w, 0], [w, h], [0, h]], np.float32)
    matrix = cv2.getPerspectiveTransform(source, flat.astype(np.float32))
    return cv2.warpPerspective(photo, matrix, (640, 480), borderValue=(90, 100, 110))


def test_a_printed_photo_never_passes_the_camera_check(any_engine):
    """The attack that matters: her photograph, printed, tilted every way in front of the camera.

    Any tilt may be the starting pose. A turn to each side is part of every order, so it is enough that no
    starting pose has both. scripts/evaluate_camera_check.py tries the same on a finer grid and two portraits.
    """
    from src.cases.example import subject_photo
    from src.cases.presence import SIDEWAYS, SOLID, looks_ahead, pose, turn_between
    from src.cases.sheet import sheet_fit
    from src.vision.preprocess import decode_image_safely

    photo, angles = decode_image_safely(subject_photo()), [-60, -45, -30, -15, 0, 15, 30, 45, 60]
    views = []
    for frame in (_held_up(photo, s, b) for s in angles for b in angles):
        faces = any_engine.analyze(frame)
        seen = pose(faces[0].landmarks) if len(faces) == 1 else None
        if seen is not None:
            views.append((seen, (frame, faces[0].landmarks)))
    assert len(views) > 40  # the detector does see most of them
    for rest, view in views:
        if looks_ahead(rest):
            passed = {
                turn
                for seen, other in views
                if (turn := turn_between(rest, seen)[0]) in SIDEWAYS
                and SOLID[0] <= sheet_fit(*view, *other) <= SOLID[1]
            }
            assert passed != set(SIDEWAYS)
