"""The evidence locker: storage, signing, Bitcoin timestamps and exports. No network."""

from __future__ import annotations

import hashlib
import io
import json
import sqlite3
import zipfile

import cv2
import numpy as np
import pytest

pytest.importorskip("opentimestamps")

from bitcoin.core import CBlockHeader  # noqa: E402
from opentimestamps.core import notary, op  # noqa: E402
from opentimestamps.core.timestamp import Timestamp  # noqa: E402

from src.config import Settings  # noqa: E402
from src.library import LibraryError, LibraryService, LibraryStore, LibraryVersionError, RecordNotFound  # noqa: E402
from src.library.export import certificate_html, proof_bundle, safe_stem  # noqa: E402
from src.vision.preprocess import ImageError  # noqa: E402

BLOCK_TIME = 1_760_000_000


class FakeBitcoin:
    """Calendars and a block explorer in one: commitments confirm once ``mine()`` is called."""

    def __init__(self) -> None:
        self.mined = False
        self.online = True
        self.root = b""
        self.submitted: list[bytes] = []

    def calendar(self, url: str):
        chain = self

        class Calendar:
            def submit(self, digest, timeout=None):
                if not chain.online:
                    raise OSError("offline")
                chain.submitted.append(digest)
                ts = Timestamp(digest)
                ts.ops.add(op.OpAppend(b"nonce")).ops.add(op.OpSHA256()).attestations.add(
                    notary.PendingAttestation(url)
                )
                return ts

            def get_timestamp(self, commitment, timeout=None):
                if not chain.mined:
                    raise KeyError("not yet")
                chain.root = commitment
                ts = Timestamp(commitment)
                ts.attestations.add(notary.BitcoinBlockHeaderAttestation(921_334))
                return ts

        return Calendar()

    def header(self, _height: int) -> bytes:
        return CBlockHeader(
            nVersion=4, hashPrevBlock=b"\0" * 32, hashMerkleRoot=self.root, nTime=BLOCK_TIME, nBits=0x1D00FFFF, nNonce=1
        ).serialize()


@pytest.fixture
def bitcoin():
    return FakeBitcoin()


@pytest.fixture
def library(tmp_path, bitcoin):
    settings = Settings(root=tmp_path, ots_calendars="https://calendar.example")
    return LibraryService(settings, calendar_factory=bitcoin.calendar, header_fetcher=bitcoin.header)


def scene(seed: int, size: tuple[int, int] = (480, 720)) -> np.ndarray:
    """A textured synthetic picture: enough structure for local features, different for every seed."""
    rng = np.random.default_rng(seed)
    h, w = size
    image = np.zeros((h, w, 3), np.float32)
    for cells in (6, 14, 40, 110):
        noise = rng.random((cells, int(cells * 1.5), 3)).astype(np.float32)
        image += cv2.resize(noise, (w, h), interpolation=cv2.INTER_CUBIC) / np.log2(cells)
    image = ((image - image.min()) / (image.max() - image.min()) * 200 + 20).astype(np.uint8).copy()
    for _ in range(20):
        centre = (int(rng.integers(w)), int(rng.integers(h)))
        colour = tuple(int(c) for c in rng.integers(0, 255, 3))
        cv2.circle(image, centre, int(rng.integers(8, 50)), colour, -1, cv2.LINE_AA)
    return image


def png(image: np.ndarray) -> bytes:
    return cv2.imencode(".png", image)[1].tobytes()


def jpeg(image: np.ndarray, quality: int = 85) -> bytes:
    return cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, quality])[1].tobytes()


class TestAdding:
    def test_a_record_survives_a_restart(self, library, tmp_path):
        data = png(scene(1))
        row = library.add_image(data, filename="C:\\photos\\harbour at dusk.png", note="Site visit").record
        assert row["title"] == "harbour at dusk" and row["filename"] == "harbour at dusk.png"
        reopened = LibraryService(Settings(root=tmp_path))
        again = reopened.require(row["id"])
        assert again["sha256"] == hashlib.sha256(data).hexdigest() and again["note"] == "Site visit"
        assert reopened.original(again) == data
        # The file name is kept beside the record, never inside it.
        assert "harbour" not in again["record_json"]

    def test_the_same_file_is_added_once(self, library):
        data = png(scene(1))
        first, second = library.add_image(data, title="A"), library.add_image(data, title="B")
        assert first.created and not second.created and second.record["id"] == first.record["id"]
        assert library.store.counts()["image"] == 1

    def test_rejects_things_that_are_not_images(self, library):
        with pytest.raises(ImageError):
            library.add_image(b"definitely not an image")
        assert library.store.counts()["image"] == 0

    def test_newest_first_in_pages_and_by_kind(self, library):
        for i in range(3):
            library.add_image(png(scene(i)), title=f"photo {i}")
        names = lambda **kw: [r["title"] for r in library.store.list_records(**kw)]  # noqa: E731
        assert names(kind="image") == ["photo 2", "photo 1", "photo 0"] and names(limit=1, offset=1) == ["photo 1"]
        assert names(kind="finding") == [] and library.store.counts() == {"image": 3, "finding": 0}

    def test_only_known_files_can_be_kept_with_a_finding(self, library):
        row = library.add_image(png(scene(1))).record
        with pytest.raises(ValueError, match="unknown evidence"):
            library.keep_finding(library.record_of(row), title="x", picture=scene(1), files={"../x": b""})
        assert library.evidence(row["id"], "../../library.db") is None

    def test_delete_removes_the_original_too(self, library):
        row = library.add_image(png(scene(1))).record
        path = library.store.original_path(row["sha256"])
        assert path.is_file()
        assert library.store.delete_record(row["id"]) and not path.exists()
        assert not library.store.delete_record(row["id"])
        with pytest.raises(RecordNotFound):
            library.require(row["id"])


class TestSigning:
    def test_signing_needs_a_key_then_verifies_as_you(self, library):
        with pytest.raises(LibraryError):
            library.add_image(png(scene(1)), sign=True)
        library.create_key()
        library.save_preferences({"signer_name": "Asha Rao"})
        row = library.add_image(png(scene(1)), sign=True).record
        assert library.record_of(row)["payload"]["author"] == "Asha Rao"
        report = library.verify_stored(row["id"])
        assert report["checks"]["signature"]["status"] == "pass"
        assert report["signer"]["relation"] == "you" and report["bound_to_image"] is True

    def test_a_second_key_never_replaces_the_first(self, library):
        first = library.create_key()["public_key"]
        with pytest.raises(LibraryError):
            library.create_key()
        assert library.signer()["public_key"] == first

    def test_signer_info_never_contains_the_private_key(self, library):
        info = library.create_key()
        pem = (library.settings.data_dir / "keys" / "signing-key.pem").read_text()
        assert pem.splitlines()[1] not in json.dumps(info)

    def test_preferences_are_validated(self, library):
        assert library.preferences() == {"timestamp_new": True, "signer_name": ""}
        for bad in ({"nope": 1}, {"timestamp_new": "yes"}):
            with pytest.raises(LibraryError):
                library.save_preferences(bad)


class TestTimestamps:
    def test_pending_then_confirmed_against_the_block(self, library, bitcoin):
        row = library.add_image(png(scene(1)), timestamp=True).record
        assert row["anchor_state"] == "pending"
        assert bitcoin.submitted == [bytes.fromhex(row["record_hash"][2:])]  # the hash and nothing else
        assert library.verify_stored(row["id"])["anchor_state"] == "pending"
        assert library.refresh(row["id"])["anchor_state"] == "pending"
        bitcoin.mined = True
        done = library.refresh(row["id"])
        assert (done["anchor_state"], done["block_height"], done["block_time"]) == ("confirmed", 921_334, BLOCK_TIME)
        report = library.verify_stored(row["id"])
        assert report["verdict"] == "verified" and report["anchor_state"] == "confirmed"

    def test_adding_offline_keeps_the_image_and_says_so(self, library, bitcoin):
        bitcoin.online = False
        result = library.add_image(png(scene(1)), timestamp=True)
        assert result.created and result.record["anchor_state"] == "none" and "No timestamp server" in result.problem
        bitcoin.online = True
        assert library.timestamp(result.record["id"])["anchor_state"] == "pending"
        with pytest.raises(LibraryError):
            library.timestamp(result.record["id"])

    def test_a_block_that_does_not_match_is_never_confirmed(self, library, bitcoin):
        row = library.add_image(png(scene(1)), timestamp=True).record
        bitcoin.mined = True
        library._header_fetcher = lambda h: bitcoin.header(h)[:36] + b"\x11" * 32 + bitcoin.header(h)[68:]
        failed = library.refresh(row["id"])
        assert failed["anchor_state"] == "failed" and failed["block_height"] is None

    def test_background_check_waits_before_asking(self, library, bitcoin):
        row = library.add_image(png(scene(1)), timestamp=True).record
        bitcoin.mined = True
        assert library.refresh_due() == 0  # just submitted
        assert library.refresh_due(now=row["submitted_at"] + 3600) == 1
        assert library.refresh_due(now=row["submitted_at"] + 7200) == 0  # nothing left to ask about

    def test_untimestamped_record_is_reported_as_such(self, library):
        row = library.add_image(png(scene(1))).record
        report = library.verify_stored(row["id"])
        assert report["anchor_state"] == "none" and report["checks"]["local_integrity"]["status"] == "pass"


class TestExports:
    def test_bundle_is_complete_and_independently_checkable(self, library, bitcoin):
        library.create_key()
        data = png(scene(1))
        row = library.add_image(
            data, filename="../../etc/Pier 7.PNG", title="Pier <7>", sign=True, timestamp=True
        ).record
        bitcoin.mined = True
        row = library.refresh(row["id"])
        record = library.record_of(row)
        signer = library.describe_signer(row["signer_key"])
        blob = proof_bundle(row, record, signer, library.store.preview(row["id"]), library.original(row))
        with zipfile.ZipFile(io.BytesIO(blob)) as bundle:
            names = set(bundle.namelist())
            assert names == {
                "Pier-7.png",
                "record.json",
                "certificate.html",
                "record-payload.json",
                "record-payload.json.ots",
                "README.txt",
            }
            assert bundle.read("Pier-7.png") == data
            # The stock OpenTimestamps client hashes this file and compares it with the proof's digest.
            digest = hashlib.sha256(bundle.read("record-payload.json")).digest()
            assert "0x" + digest.hex() == row["record_hash"] and digest in bundle.read("record-payload.json.ots")
            page = bundle.read("certificate.html").decode()
        assert "Pier &lt;7&gt;" in page and "<7>" not in page and "<script" not in page
        assert "921,334" in page and row["sha256"] in page

    def test_certificate_does_not_overstate_a_pending_timestamp(self, library):
        row = library.add_image(png(scene(1)), timestamp=True).record
        page = certificate_html(row, library.record_of(row), library.describe_signer(""), None)
        assert "not confirmed yet" in page and "Existed by" not in page and "Not signed" in page

    def test_safe_stem(self):
        assert safe_stem("a/b\\c: d?", "x") == "a-b-c-d" and safe_stem("///", "x") == "x"
        assert safe_stem("घाट at dawn", "x").startswith("घ")


def test_a_library_from_another_version_is_refused_untouched(tmp_path):
    store = LibraryStore(tmp_path)
    store.counts()
    with sqlite3.connect(store.path) as conn:
        conn.execute("PRAGMA user_version = 99")
    conn.close()
    before = store.path.read_bytes()
    with pytest.raises(LibraryVersionError, match="format 99"):
        LibraryStore(tmp_path).counts()
    assert store.path.read_bytes() == before
