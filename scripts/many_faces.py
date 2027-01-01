#!/usr/bin/env python3
"""
What "99.65% accurate" turns into when one face is compared with many:  python scripts/many_faces.py

For each number of faces compared, this prints the chance that at least one stranger is called a match, once with
the engine's usual fixed threshold and once with the line that moves (src/verification/odds.py). It is arithmetic
on the false match rates in docs/results/lfw_benchmark.json, not a new measurement. A line that lies beyond the
smallest rate that was measured is marked "extrapolated".
"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.verification.odds import CALIBRATIONS, chance_of_any, lines_for  # noqa: E402
from src.vision.face_detector import OpenCVFaceEngine  # noqa: E402
from src.vision.onnx_engine import ENGINE_SPECS  # noqa: E402

FACES = (1, 10, 25, 60, 100, 1000)
FIXED = {OpenCVFaceEngine.name: OpenCVFaceEngine.default_threshold} | {
    f"onnx-{key}": spec.default_threshold for key, spec in ENGINE_SPECS.items()
}


def main() -> int:
    for name, calibration in CALIBRATIONS.items():
        engine, fixed = SimpleNamespace(name=name), FIXED[name]
        print(f"\n{name} ({calibration.source})")
        print(f"{'faces':>6}  {'fixed ' + format(fixed, '.3f'):>12}  {'moving line':>12}  {'its chance':>10}")
        for faces in FACES:
            lines = lines_for(engine, faces, possible=fixed)
            at_fixed = chance_of_any(calibration.fmr_at(fixed), faces)
            at_line = chance_of_any(calibration.fmr_at(lines.strong), faces)
            note = "  extrapolated" if lines.extrapolated else ""
            print(f"{faces:>6}  {at_fixed:>12.2%}  {lines.strong:>12.3f}  {at_line:>10.2%}{note}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
