"""The live check from a terminal: the camera of this computer, and one line of instructions at a time."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import cv2
import numpy as np

from .presence import LiveCheck

__all__ = ["check_at_camera"]

_SAY = {
    "left": "turn your head to your left",
    "right": "turn your head to your right",
    "up": "look up",
    "down": "look down",
}


def check_at_camera(
    engine: Any,
    on_file: np.ndarray,
    threshold: float,
    *,
    ui: Any,
    open_camera: Callable[[], Any] = lambda: cv2.VideoCapture(0),
    max_frames: int = 3000,
) -> str:
    """ "" when the person on file is at the camera, otherwise the reason. Frames are never written anywhere."""
    camera = open_camera()
    try:
        if not camera.isOpened():
            return "no camera could be opened, so the web search cannot run"
        ui.step("Checking that the person in the photo is at the camera")
        check, said = LiveCheck(on_file, threshold=threshold), ""
        for _ in range(max_frames):
            ok, frame = camera.read()
            if not ok:
                return "the camera stopped, so the web search cannot run"
            seen = check.see(engine.analyze(frame), frame)
            say = seen.hint or (_SAY[seen.ask] if seen.state == "turn" else "look straight at the camera")
            if say != said:
                ui.info(f"[{seen.done}/{seen.total}] {say}")
                said = say
            if seen.state == "passed":
                return ""
            if seen.state == "failed":
                return f"the live check did not pass: {seen.hint}"
        return "the live check took too long"
    finally:
        camera.release()
