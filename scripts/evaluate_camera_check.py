#!/usr/bin/env python3
"""
Can a printed photograph pass the camera check?  python scripts/evaluate_camera_check.py --json out.json

THE ATTACK
==========
Somebody holds a print of another person's portrait up to the camera and tilts it, to imitate the four turns the
check asks for. Each portrait is put in front of a simulated camera at every angle in a grid and goes through the
real face detector. Then every pair of angles is tried: one to be accepted as looking ahead, the other as a turn.
That is a stronger attack than tilting a straight print, because the print may start out tilted.

Every order the check can draw has a turn to the left and one to the right, both from nearly the same starting
pose. So a print could only pass the whole check from a pose that has both.

WHAT THIS DOES AND DOES NOT SHOW
================================
* The rules under test are those of src/cases/presence.py, applied by its own code.
* The prints are the two public-domain portraits of the built-in example, tilted by computer. Bent prints, masks, a
  video on a screen, other faces and real cameras are not in it. A live face swap is expected to pass.
* It says nothing about how often the right person is refused. That needs people.
* This is not a presentation attack test in the sense of ISO/IEC 30107-3.
"""

from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.cases.presence import NOD_REST, SIDEWAYS, SOLID, YAW_REST, Pose, looks_ahead, pose, turn_between  # noqa: E402
from src.cases.sheet import sheet_fit  # noqa: E402
from src.vision.face_detector import OpenCVFaceEngine, cosine_similarity  # noqa: E402
from src.vision.onnx_engine import OnnxFaceEngine, available_engines  # noqa: E402

PORTRAITS = {"Grace Hopper": "subject.jpg", "Eileen Collins": "2.jpg"}
ASIDE, BACK = range(-65, 66, 5), range(-60, 61, 5)


def held_up(photo: np.ndarray, sideways: float, back: float, distance: float = 2.6) -> np.ndarray:
    """What a 640 by 480 camera sees of a flat print turned by these angles, in degrees."""
    h, w = photo.shape[:2]
    corners = np.array([[-w, -h, 0], [w, -h, 0], [w, h, 0], [-w, h, 0]]) / 2 / max(w, h)
    y, x = np.radians(sideways), np.radians(back)
    turn = np.array([[np.cos(y), 0, np.sin(y)], [0, 1, 0], [-np.sin(y), 0, np.cos(y)]])
    tip = np.array([[1, 0, 0], [0, np.cos(x), -np.sin(x)], [0, np.sin(x), np.cos(x)]])
    seen = corners @ (tip @ turn).T
    flat = seen[:, :2] / (seen[:, 2:] + distance) * 900.0 + (320, 240)
    source = np.array([[0, 0], [w, 0], [w, h], [0, h]], np.float32)
    matrix = cv2.getPerspectiveTransform(source, flat.astype(np.float32))
    return cv2.warpPerspective(photo, matrix, (640, 480), borderValue=(90, 100, 110))


def evaluate(job: tuple[str, str]) -> dict[str, Any]:
    key, file = job
    models = ROOT / "models"
    engine: Any = OpenCVFaceEngine(models) if key == "opencv" else OnnxFaceEngine(models, key)
    photo = np.asarray(cv2.imread(str(ROOT / "src" / "cases" / "example" / file)))
    on_file = max(engine.analyze(photo), key=lambda f: f.area).embedding
    ahead: list[tuple[str, Pose, Any]] = []
    turned: list[tuple[str, Pose, Any]] = []
    for aside in ASIDE:
        for back in BACK:
            frame = held_up(photo, aside, back)
            faces = [f for f in engine.analyze(frame) if f.embedding is not None]
            seen = pose(faces[0].landmarks) if len(faces) == 1 else None
            if seen is None:
                continue
            tilt = (f"{aside:+d}/{back:+d}", seen, (frame, faces[0].landmarks))
            score = cosine_similarity(on_file, faces[0].embedding)
            if score >= engine.default_threshold and looks_ahead(seen):
                ahead.append(tilt)
            if score >= engine.default_threshold * 0.8:  # what LiveCheck asks for during a turn
                turned.append(tilt)
    points: dict[str, int] = {}
    solid: list[tuple[str, Pose, str]] = []
    for start, rest, view in ahead:
        for end, seen, other in turned:
            turn, _ = turn_between(rest, seen)
            if turn:
                points[turn] = points.get(turn, 0) + 1
            if turn in SIDEWAYS and SOLID[0] <= sheet_fit(*view, *other) <= SOLID[1]:
                solid.append((turn, rest, f"{start} to {end}"))
    both = {
        (a, b)
        for side, rest, a in solid
        for other_side, other_rest, b in solid
        if side == "left"
        and other_side == "right"
        and abs(rest.yaw - other_rest.yaw) < YAW_REST
        and abs(rest.nod - other_rest.nod) < NOD_REST
    }
    return {
        "poses_seen": len(turned),
        "accepted_as_looking_ahead": len(ahead),
        "pairs": len(ahead) * len(turned),
        "a_turn_by_the_points": dict(sorted(points.items())),
        "to_the_side_and_not_flat": {side: sum(t == side for t, _, _ in solid) for side in SIDEWAYS},
        "poses_with_both_sides": len(both),
        "examples": [f"{t}: {tilts}" for t, _, tilts in solid[:5]],
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--json", type=Path, default=None)
    args = ap.parse_args()
    keys = ["opencv", *(k for k in available_engines(ROOT / "models") if k == "arcface-r50")]
    jobs = [(key, file) for key in keys for file in PORTRAITS.values()]
    out: dict[str, Any] = {}
    with ProcessPoolExecutor(max_workers=4) as pool:
        for (key, file), result in zip(jobs, pool.map(evaluate, jobs), strict=True):
            name = next(n for n, f in PORTRAITS.items() if f == file)
            out[f"{key}, {name}"] = result
            print(f"{key}, {name}")
            for what, value in result.items():
                print(f"    {what.replace('_', ' ')}: {value}")
    if args.json:
        args.json.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
