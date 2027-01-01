"""
Build the Windows app:  python scripts/build_app.py

Makes dist/FaceProof/FaceProof.exe and dist/FaceProof-<version>-windows.zip. They run on Windows 10 and 11
without Python or Node. Run it on Windows, in an environment with requirements-build.txt installed, after
building the interface (cd web && npm ci && npm run build && npm run build:verifier) and fetching the face
models (python scripts/fetch_models.py).

Then test what was built:  python -m pytest tests/test_windows_app.py
"""

from __future__ import annotations

import importlib.metadata
import importlib.util
import re
import shutil
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from scripts.fetch_models import MODELS, sha256_of  # noqa: E402
from src import __version__  # noqa: E402

BUILD = ROOT / "build"
DIST = ROOT / "dist"
APP = DIST / "FaceProof"
FILES = APP / "_internal"  # where PyInstaller puts everything but the .exe

# Folders the app reads, at the same place as in the repository so that PROJECT_ROOT finds them.
RESOURCES = ("web/dist", "web/dist-verifier", "src/cases/example")

# The desk is useless without a face engine, so the two models of the OpenCV Zoo travel with it. Their licences
# allow that (YuNet: MIT, SFace: Apache-2.0). The InsightFace weights are for research only and never do.
FACE_MODELS = tuple(f"models/{m['filename']}" for m in MODELS)

# Not needed for the desk, the locker or the proof checker. Features that miss them say so (config.not_installed).
LEFT_OUT = (
    "onnxruntime",  # the optional ArcFace models, whose weights are non-commercial and never shipped
    *("web3", "ens", "eth_account", "solcx", "aiohttp", "ckzg"),  # the optional Ethereum-style registry
    *("tkinter", "win32com", "pythonwin", "setuptools", "pip", "pytest", "httpx", "websockets", "watchfiles"),
    # pywin32, which logging and numpy.testing would use if they were asked to.
    *("win32api", "win32con", "win32evtlog", "win32evtlogutil", "win32pdh", "pywintypes"),
    *("cv2.gapi", "numpy.f2py", "pydantic.mypy", "src.main", "src.tamper_suite"),
)
# OpenCV's video reader, 29 MB. FaceProof only opens pictures.
UNUSED_LIBRARIES = "opencv_videoio_ffmpeg*.dll"

# What must never be in the app, whatever put it there. certifi's cacert.pem holds public certificates only.
FORBIDDEN = re.compile(
    r"(^|/)(\.env[^/]*|[^/]+\.(pem|key|onnx|db)|serpapi-key[^/]*|insightface|keystore|localchain\.json)(/|$)", re.I
)
ALLOWED = ("certifi/cacert.pem", *FACE_MODELS)

README = """FaceProof {version}

Start: double-click FaceProof. It opens in your web browser. Nothing is installed, and nothing is sent anywhere
unless you ask for it.

Windows may say "Windows protected your PC" the first time, because this app is not signed with a paid
certificate. Choose "More info", then "Run anyway", if you got it from the project's own page:
https://github.com/satyamshrivastav955-dotcom/face-blockchain-verification

The "N" editions of Windows also need Microsoft's free Media Feature Pack (Settings, Optional features).

Quit: use "Quit FaceProof" in Settings, or right-click the FaceProof icon next to the clock.

Your evidence locker is in the folder .faceproof in your user folder, not here. Back that folder up. To update,
quit FaceProof and replace this folder with the new one. To remove FaceProof, delete this folder; your evidence
stays.

A web search needs your own SerpApi key, which you can add in Settings. The example and your own photos work
without one. Not included: the more accurate ArcFace models, whose weights are licensed for research only, and
the blockchain registry.

FaceProof is free software under the MIT licence. The parts it is built from are listed in the licenses folder.
"""


YUNET_LICENCE = """YuNet, face_detection_yunet_2023mar.onnx, unchanged
https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet

MIT License

Copyright (c) 2020 Shiqi Yu <shiqi.yu@gmail.com>

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
"""
SFACE_NOTICE = """SFace, face_recognition_sface_2021dec.onnx, unchanged
https://github.com/opencv/opencv_zoo/tree/main/models/face_recognition_sface
SFace was contributed by Yaoyao Zhong; the ONNX conversion is by Chengrui Wang.
Licence: Apache License, Version 2.0"""


def version_file() -> Path:
    """The details Windows shows for the .exe, for example in Task Manager."""
    numbers = tuple(int(n) for n in (__version__.split(".") + ["0"] * 4)[:4])
    strings = {
        "CompanyName": "FaceProof",
        "FileDescription": "FaceProof",
        "FileVersion": __version__,
        "LegalCopyright": "MIT licence",
        "OriginalFilename": "FaceProof.exe",
        "ProductName": "FaceProof",
        "ProductVersion": __version__,
    }
    table = ", ".join(f"StringStruct({k!r}, {v!r})" for k, v in strings.items())
    path = BUILD / "version.txt"
    path.write_text(
        f"VSVersionInfo(ffi=FixedFileInfo(filevers={numbers}, prodvers={numbers}), kids=["
        f"StringFileInfo([StringTable('040904B0', [{table}])]), "
        "VarFileInfo([VarStruct('Translation', [1033, 1200])])])",
        encoding="utf-8",
    )
    return path


def freeze() -> None:
    import PyInstaller.__main__

    BUILD.mkdir(exist_ok=True)
    entry = BUILD / "FaceProof.py"
    entry.write_text("import sys\n\nfrom src.desktop.__main__ import main\n\nsys.exit(main())\n", encoding="utf-8")
    c2pa = importlib.util.find_spec("c2pa")
    if c2pa is None or c2pa.origin is None:
        raise SystemExit("c2pa-python is not installed: pip install -r requirements-build.txt -c constraints.txt")
    # Named by itself, because the package also carries 290 MB of linker files.
    c2pa_library = Path(c2pa.origin).parent / "libs" / "c2pa_c.dll"
    PyInstaller.__main__.run(
        [
            str(entry),
            "--name=FaceProof",
            "--onedir",
            "--windowed",
            "--noconfirm",
            "--clean",
            "--log-level=WARN",
            f"--distpath={DIST}",
            f"--workpath={BUILD}",
            f"--specpath={BUILD}",
            f"--paths={ROOT}",
            f"--icon={ROOT / 'assets' / 'faceproof.ico'}",
            f"--version-file={version_file()}",
            f"--add-binary={c2pa_library};c2pa/libs",
            *(f"--add-data={ROOT / name};{name}" for name in RESOURCES),
            *(f"--add-data={ROOT / name};models" for name in FACE_MODELS),
            *(f"--exclude-module={name}" for name in LEFT_OUT),
        ]
    )


def trim() -> None:
    for path in FILES.rglob(UNUSED_LIBRARIES):
        path.unlink()


def bundled_distributions() -> set[str]:
    """The installed packages of which any file or module went into the app."""
    from PyInstaller.archive.readers import CArchiveReader

    modules = set(CArchiveReader(str(APP / "FaceProof.exe")).open_embedded_archive("PYZ.pyz").toc)
    names = {m.partition(".")[0] for m in modules} | {p.name.partition(".")[0] for p in FILES.iterdir()}
    owners = importlib.metadata.packages_distributions()
    return {owner for name in names for owner in owners.get(name, [])}


# Packages that name their licence but do not carry its text, and one with the same licence that does.
SAME_LICENCE = {"c2pa-python": "requests"}  # Apache-2.0


def licence_texts(name: str) -> str:
    files = importlib.metadata.distribution(name).files or []
    wanted = [f for f in files if re.search(r"(^|/)(licen[cs]e|copying|notice)[^/]*$", f.as_posix(), re.I)]
    paths = [Path(str(f.locate())) for f in wanted if f.suffix not in (".py", ".pyc")]
    return "\n\n".join(p.read_text(encoding="utf-8", errors="replace") for p in paths if p.is_file())


def write_licences() -> int:
    """The licence of every part, which most of them require to travel with a copy."""
    folder = APP / "licenses"
    folder.mkdir()
    shutil.copyfile(ROOT / "LICENSE", folder / "FaceProof.txt")
    (folder / "YuNet face detector.txt").write_text(YUNET_LICENCE, encoding="utf-8")
    apache = licence_texts("requests")  # the same licence, word for word
    (folder / "SFace face recogniser.txt").write_text(f"{SFACE_NOTICE}\n\n{apache}", encoding="utf-8")
    # python.org and conda name the interpreter's own licence differently.
    python = [Path(sys.base_prefix) / name for name in ("LICENSE.txt", "LICENSE_PYTHON.txt")]
    shutil.copyfile(next(p for p in python if p.is_file()), folder / "Python.txt")
    listing = []
    for name in sorted(bundled_distributions(), key=str.lower):
        info = importlib.metadata.metadata(name).json
        classes = [c.rpartition(" :: ")[2] for c in info.get("classifier", []) if c.startswith("License")]
        field = str(info.get("license", ""))  # some packages put the whole text here
        licence = info.get("license_expression") or ", ".join(classes) or (field if len(field) < 60 else "")
        home = info.get("home_page") or next(iter(info.get("project_url", [])), "").partition(", ")[2]
        body = licence_texts(name) or licence_texts(SAME_LICENCE.get(name, name))
        if not body:
            print(f"warning: no licence text found for {name}; add one before publishing the app", file=sys.stderr)
        title = f"{name} {info['version']}"
        head = f"{title}\nLicence: {licence or 'see below'}\n{home}"
        (folder / f"{name}.txt").write_text(f"{head}\n\n{body}", encoding="utf-8")
        listing.append(f"{title}: {licence or 'see its file'}")
    (folder / "index.txt").write_text(
        "Python packages in this app. The LGPL ones can be replaced: change them and rebuild the app from its "
        "source with scripts/build_app.py.\n\n" + "\n".join(listing) + "\n",
        encoding="utf-8",
    )
    return len(listing)


def is_the_model(model: dict[str, Any]) -> bool:
    path = ROOT / "models" / model["filename"]
    return path.is_file() and sha256_of(path) == model["sha256"]


def forbidden_files() -> list[str]:
    names = [p.relative_to(APP).as_posix() for p in APP.rglob("*")]
    return [n for n in names if FORBIDDEN.search(n) and not n.endswith(ALLOWED)]


def main() -> int:
    if sys.platform != "win32":
        print("the Windows app can only be built on Windows", file=sys.stderr)
        return 1
    if importlib.util.find_spec("PyInstaller") is None:
        print("PyInstaller is missing: pip install -r requirements-build.txt -c constraints.txt", file=sys.stderr)
        return 1
    if not all((ROOT / name).is_dir() for name in RESOURCES):
        print("build the interface first: cd web && npm ci && npm run build && npm run build:verifier", file=sys.stderr)
        return 1
    if not all(is_the_model(m) for m in MODELS):
        print("fetch the face models first: python scripts/fetch_models.py", file=sys.stderr)
        return 1
    freeze()
    trim()
    count = write_licences()
    (APP / "Read me first.txt").write_text(README.format(version=__version__), encoding="utf-8")
    found = forbidden_files()
    if found:
        shutil.rmtree(APP)
        print(f"stopped, and removed the build: it contained {', '.join(found)}", file=sys.stderr)
        return 1
    archive = DIST / f"FaceProof-{__version__}-windows"
    shutil.make_archive(str(archive), "zip", DIST, APP.name)
    size = sum(p.stat().st_size for p in APP.rglob("*") if p.is_file())
    zipped = archive.with_name(archive.name + ".zip").stat().st_size
    print(f"{APP}: {size / 1e6:.0f} MB, {count} packages; {archive.name}.zip: {zipped / 1e6:.0f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
