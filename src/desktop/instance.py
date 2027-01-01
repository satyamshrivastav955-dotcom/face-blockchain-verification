"""One running app per library, and a way for a second start to find the first."""

from __future__ import annotations

import json
import os
import socket
import sys
import time
from pathlib import Path
from typing import IO

import requests

__all__ = ["HOST", "Instance", "claim_or_find", "listen"]

HOST = "127.0.0.1"
# Far past the end of the file: Windows makes locked bytes unreadable, and the second start reads the rest.
_LOCKED_BYTE = 1 << 20


def _try_lock(file: IO[str]) -> bool:
    try:
        if sys.platform == "win32":
            import msvcrt

            file.seek(_LOCKED_BYTE)
            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


class Instance:
    """The claim on a library folder, held in ``app.json``.

    The operating system drops the lock when the process ends, however it ends, so a crash never leaves a
    claim behind. The file says where the running app can be reached.
    """

    def __init__(self, file: IO[str]) -> None:
        self._file = file

    @classmethod
    def claim(cls, folder: Path) -> Instance | None:
        """None when another process already runs the app on this folder."""
        folder.mkdir(parents=True, exist_ok=True)
        file = open(folder / "app.json", "a+", encoding="utf-8")  # stays open for as long as the app runs
        if not _try_lock(file):
            file.close()
            return None
        file.truncate(0)  # the address a crashed app left behind
        return cls(file)

    def announce(self, url: str) -> None:
        self._file.seek(0)
        self._file.write(json.dumps({"url": url, "pid": os.getpid()}))
        self._file.flush()

    def withdraw(self) -> None:
        """Stop sending new starts here: this app is about to end."""
        self._file.truncate(0)

    def release(self) -> None:
        self.withdraw()
        self._file.close()


def _answering(folder: Path) -> str | None:
    """The address of the app that holds *folder*, if it is up."""
    try:
        url = json.loads((folder / "app.json").read_text(encoding="utf-8"))["url"]
        with requests.Session() as session:
            session.trust_env = False  # a proxy cannot reach this computer's own address
            if "version" in session.get(f"{url}/api/health", timeout=5).json():
                return url
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def claim_or_find(folder: Path, timeout: float = 40) -> Instance | str | None:
    """The claim on *folder*, or the address of the app that has it.

    The other app may still be starting, or may be closing and give the folder up, so both are tried until
    *timeout*. None means that it holds the folder and does not answer.
    """
    deadline = time.monotonic() + timeout
    while True:
        found = Instance.claim(folder) or _answering(folder)
        if found or time.monotonic() > deadline:
            return found
        time.sleep(0.2)


def _in_use(port: int) -> bool:
    """Whether something answers on *port*.

    Asked first because Windows lets a program take 127.0.0.1:port while another one has the same port on
    all addresses, which would cut that one off from this computer.
    """
    try:
        socket.create_connection((HOST, port), timeout=0.25).close()
    except OSError:
        return False
    return True


def listen(preferred: int, attempts: int = 20) -> socket.socket:
    """A socket on *preferred* or one of the ports after it, else on any free port."""
    for port in [*range(preferred, preferred + attempts), 0]:
        if port and _in_use(port):
            continue
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        if sys.platform == "win32":
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            sock.bind((HOST, port))
        except OSError:  # taken in the meantime, or reserved by Windows
            sock.close()
            continue
        return sock
    raise OSError("no free port on this computer")
