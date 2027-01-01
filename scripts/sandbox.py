"""
Run the app on throwaway data:  python scripts/sandbox.py [--port 8766]

For working on the interface and for the screenshots in the README. The evidence locker lives in a temporary
folder that is deleted on exit, and Bitcoin is simulated in memory: timestamps are accepted at once
and "confirm" when checked again a few seconds later. There are no search keys, so nothing is sent anywhere,
and nothing made here is proof of anything.
"""

from __future__ import annotations

import argparse
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import uvicorn  # noqa: E402
from bitcoin.core import CBlockHeader  # noqa: E402
from opentimestamps.core import notary, op  # noqa: E402
from opentimestamps.core.timestamp import Timestamp  # noqa: E402

from src.config import Settings  # noqa: E402
from src.library import LibraryService  # noqa: E402
from src.web.app import create_app  # noqa: E402

FIRST_BLOCK = 929_140


class SimulatedBitcoin:
    """Calendars and a block explorer in one process. A commitment is "mined" ``delay`` seconds after submission."""

    def __init__(self, delay: float) -> None:
        self.delay = delay
        self.seen: dict[bytes, float] = {}
        self.blocks: list[tuple[bytes, int]] = []

    def calendar(self, url: str):
        chain = self

        class Calendar:
            def submit(self, digest, timeout=None):
                stamp = Timestamp(digest)
                leaf = stamp.ops.add(op.OpAppend(b"sandbox")).ops.add(op.OpSHA256())
                leaf.attestations.add(notary.PendingAttestation(url))
                chain.seen[leaf.msg] = time.time()
                return stamp

            def get_timestamp(self, commitment, timeout=None):
                if time.time() - chain.seen.get(commitment, 0) < chain.delay:
                    raise KeyError("not in a block yet")
                stamp = Timestamp(commitment)
                stamp.attestations.add(notary.BitcoinBlockHeaderAttestation(FIRST_BLOCK + len(chain.blocks)))
                chain.blocks.append((commitment, int(time.time())))
                return stamp

        return Calendar()

    def header(self, height: int) -> bytes:
        root, when = self.blocks[height - FIRST_BLOCK]
        return CBlockHeader(
            nVersion=4, hashPrevBlock=b"\0" * 32, hashMerkleRoot=root, nTime=when, nBits=0x1D00FFFF, nNonce=1
        ).serialize()


def build(folder: str, *, delay: float = 20):
    """The app on an empty evidence locker in *folder*, with the simulated chain behind it."""
    # Settings built by hand, not with load_settings: no .env, so no real key or address can leak in.
    settings = Settings(
        root=ROOT, data_path=Path(folder), models_path=ROOT / "models", ots_calendars="https://calendar.sandbox.invalid"
    )
    bitcoin = SimulatedBitcoin(delay)
    library = LibraryService(settings, calendar_factory=bitcoin.calendar, header_fetcher=bitcoin.header)
    return create_app(settings, library=library), library, bitcoin


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--delay", type=float, default=20, help="seconds until a timestamp can confirm")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="faceproof-sandbox-", ignore_cleanup_errors=True) as folder:
        app, _, _ = build(folder, delay=args.delay)
        print(f"Sandbox on http://127.0.0.1:{args.port} (simulated Bitcoin, temporary locker)", flush=True)
        uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")
    return 0


if __name__ == "__main__":
    sys.exit(main())
