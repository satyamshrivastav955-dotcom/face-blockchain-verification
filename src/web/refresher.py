"""Background check for pending Bitcoin timestamps, so a record confirms without anyone pressing a button."""

from __future__ import annotations

import logging
import threading

from ..library import LibraryService

__all__ = ["TimestampRefresher"]

log = logging.getLogger("faceproof.timestamps")


class TimestampRefresher:
    """Calls ``refresh_due`` shortly after start and then at a fixed interval, until stopped.

    ``refresh_due`` only touches records the user chose to timestamp and that have waited long enough,
    so an idle library causes no network traffic at all.
    """

    def __init__(self, library: LibraryService, *, first_delay: float = 5.0, interval: float = 15 * 60) -> None:
        self._library = library
        self._first_delay = first_delay
        self._interval = interval
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="faceproof-timestamps", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        delay = self._first_delay
        while not self._stop.wait(delay):
            delay = self._interval
            try:
                confirmed = self._library.refresh_due()
                if confirmed:
                    log.info("%d timestamp(s) confirmed in Bitcoin", confirmed)
            except Exception:  # noqa: BLE001 - offline or a locked file: try again next time
                log.warning("could not check pending timestamps", exc_info=True)
