#!/usr/bin/env python3
"""
Rebuild the pictures of the built-in example:  python scripts/make_example.py

Writes src/cases/example/. The two portraits are in the public domain and ship with matplotlib (Grace Hopper,
US Navy) and scikit-image (Eileen Collins, NASA); the cup of coffee ships with scikit-image (CC0). Every other
picture is an ordinary edit of the first one: cropped, mirrored, shrunk, tilted, saved badly. Nobody is shown
anywhere they were not. Needs: pip install matplotlib scikit-image
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import cv2
import numpy as np

OUT = Path(__file__).resolve().parent.parent / "src" / "cases" / "example"


def packaged(module: str, path: str) -> np.ndarray:
    spec = importlib.util.find_spec(module)
    assert spec and spec.origin, f"pip install {module}"
    image = cv2.imread(str(Path(spec.origin).parent / path))
    assert image is not None, path
    return image


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    portrait = packaged("matplotlib", "mpl-data/sample_data/grace_hopper.jpg")
    other, still = packaged("skimage", "data/astronaut.png"), packaged("skimage", "data/coffee.png")
    h, w = portrait.shape[:2]
    grey = np.repeat(cv2.cvtColor(portrait, cv2.COLOR_BGR2GRAY)[:, :, None], 3, axis=2)
    grain = np.random.default_rng(1).normal(0, 26, portrait.shape)
    turn = cv2.getRotationMatrix2D((w / 2, h * 0.42), 24, 1.25)
    tilted = cv2.warpAffine(portrait, turn, (w, h), borderMode=cv2.BORDER_REFLECT)
    small = cv2.resize(portrait, (80, 80 * h // w), interpolation=cv2.INTER_AREA)
    pictures = [
        ("subject.jpg", "Grace Hopper", portrait, 90),
        ("1.jpg", "The same photo, cropped and mirrored", cv2.flip(portrait[20:430, 90:430], 1), 88),
        ("2.jpg", "Another person", other, 86),
        ("3.jpg", "Black and white, full of grain", np.clip(grey + grain, 0, 255).astype(np.uint8), 45),
        ("4.jpg", "Nobody in it", still, 84),
        ("5.jpg", "An 80-pixel thumbnail", small, 90),
        ("6.jpg", "Tilted, and saved badly", tilted, 20),
    ]
    pages = []
    for name, title, image, quality in pictures:
        ok, data = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, quality])
        assert ok
        (OUT / name).write_bytes(data.tobytes())
        if name != "subject.jpg":
            pages.append({"image": name, "title": title, "page_url": f"https://example.com/page-{name[0]}"})
    (OUT / "pages.json").write_text(json.dumps(pages, indent=2) + "\n", encoding="utf-8")
    print(f"{len(pictures)} pictures, {sum(p.stat().st_size for p in OUT.iterdir()) // 1024} KB in {OUT}")


if __name__ == "__main__":
    main()
