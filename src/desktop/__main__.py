"""Start the app without a terminal, or bring up the one that is already running:  python -m src.desktop"""

from __future__ import annotations

import argparse
import logging
import os
import sys
import threading
import time
import webbrowser
from pathlib import Path

from ..config import PACKAGED, PROJECT_ROOT, ConfigError, load_settings
from .instance import HOST, Instance, claim_or_find, listen

__all__ = ["main"]

PORT = 8765
log = logging.getLogger("faceproof")


def open_page(url: str) -> None:
    if PACKAGED and sys.platform == "win32":
        # The app's own folder comes first in its DLL search path, and a browser started from here would
        # inherit that and could load our libraries instead of its own.
        import ctypes

        kernel32 = ctypes.WinDLL("kernel32")
        kernel32.SetDllDirectoryW(None)
        try:
            webbrowser.open(url)
        finally:
            kernel32.SetDllDirectoryW(ctypes.c_wchar_p(getattr(sys, "_MEIPASS", None)))
    else:
        webbrowser.open(url)


def report_problem(text: str, *, window: bool) -> None:
    log.error(text)
    if window and sys.platform == "win32":
        from .tray import show_error

        show_error(text)


def write_log(folder: Path) -> None:
    """A windowed program has no output, and libraries that print to it would fail. Only warnings are kept."""
    stream = open(folder / "app.log", "w", encoding="utf-8", buffering=1)
    sys.stdout = sys.stdout or stream
    sys.stderr = sys.stderr or stream
    logging.basicConfig(stream=stream, level=logging.WARNING, format="%(asctime)s %(name)s: %(message)s")


def serve(instance: Instance, port: int, *, browser: bool) -> None:
    # Imported late: these take most of the start-up time, and a second start does without them.
    import uvicorn

    from ..web.app import create_app

    sock = listen(port)
    url = f"http://{HOST}:{sock.getsockname()[1]}"

    def quit_app() -> None:
        instance.withdraw()
        server.should_exit = True

    app = create_app(load_settings(), allowed_hosts={HOST, "localhost"}, on_quit=quit_app)
    server = uvicorn.Server(
        uvicorn.Config(app, log_config=None, access_log=False, ws="none", timeout_graceful_shutdown=20)
    )

    def when_ready() -> None:
        while not server.started:
            if server.should_exit:
                return
            time.sleep(0.02)
        instance.announce(url)
        if browser:
            open_page(url)

    threading.Thread(target=when_ready, name="faceproof-open", daemon=True).start()
    tray = None
    if browser and sys.platform == "win32":
        from .tray import Tray

        tray = Tray(on_open=lambda: open_page(url), on_quit=quit_app)
        tray.start()
    try:
        server.run(sockets=[sock])
    finally:
        if tray is not None:
            tray.stop()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="FaceProof", description=__doc__)
    parser.add_argument("--port", type=int, default=PORT, help="the first port to try")
    parser.add_argument("--no-browser", action="store_true", help="only run the server: no page, no icon")
    args = parser.parse_args(argv)
    browser = not args.no_browser
    if PACKAGED:
        # The Content Credentials library looks for its DLL in the current folder first. That is wherever the
        # app was started from, a Downloads folder for example, so it is moved to the app's own files.
        os.chdir(PROJECT_ROOT)

    try:
        folder = load_settings().data_dir
        instance = claim_or_find(folder)
    except (OSError, ConfigError) as exc:
        report_problem(f"FaceProof could not start.\n\n{exc}", window=browser)
        return 1
    if instance is None:
        report_problem(
            "FaceProof is already running but does not answer. Restart your computer, then try again.", window=browser
        )
        return 1
    if isinstance(instance, str):
        if browser:
            open_page(instance)
        return 0

    try:
        write_log(folder)
        serve(instance, args.port, browser=browser)
    except KeyboardInterrupt:
        pass
    except Exception as exc:  # noqa: BLE001 - nobody sees a traceback here, so it goes to the log
        log.exception("the app stopped")
        report_problem(f"FaceProof had to stop.\n\n{exc}\n\nDetails are in {folder / 'app.log'}", window=browser)
        return 1
    finally:
        instance.release()
    return 0


if __name__ == "__main__":
    sys.exit(main())
