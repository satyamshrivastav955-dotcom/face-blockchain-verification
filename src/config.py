"""Configuration loaded from the environment (.env)."""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path

__all__ = ["Settings", "load_settings", "not_installed", "ConfigError", "PACKAGED", "PROJECT_ROOT"]

PROJECT_ROOT = Path(__file__).resolve().parent.parent
"""Where the files that ship with the code are: web/dist, web/dist-verifier, contracts/.

The repository root in a source checkout. In the Windows app PyInstaller gives modules a ``__file__``
inside the app's ``_internal`` folder, and scripts/build_app.py puts the same files at the same places there.
"""

PACKAGED = bool(getattr(sys, "frozen", False))
"""True in the Windows app. Its folder is replaced by every update, so nothing the user adds may live in it."""

DEFAULT_VERIFIER_URL = "https://satyamshrivastav955-dotcom.github.io/face-blockchain-verification/verifier/"


class ConfigError(RuntimeError):
    """Configuration is missing or invalid."""


def not_installed(part: str, how_to_get_it: str) -> str:
    """Why an optional part is missing, as advice that fits how FaceProof was installed."""
    if PACKAGED:
        return f"{part} is not included in the FaceProof Windows app; run FaceProof from its source code to use it"
    return f"{part} is not installed ({how_to_get_it})"


def _env(key: str, default: str = "") -> str:
    return (os.environ.get(key) or default).strip()


def _env_int(key: str, default: int) -> int:
    raw = _env(key)
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ConfigError(f"{key} must be an integer, got {raw!r}") from exc


def _env_float(key: str, default: float) -> float:
    raw = _env(key)
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError as exc:
        raise ConfigError(f"{key} must be a number, got {raw!r}") from exc


@dataclass
class Settings:
    # search
    search_provider: str = "serpapi_lens"
    serpapi_key: str = ""
    tineye_api_key: str = ""
    fixture_path: str = ""

    # chain
    chain_name: str = "base-sepolia"
    chain_id: int = 84532
    rpc_url: str = "https://sepolia.base.org"
    explorer_base: str = "https://sepolia.basescan.org"
    private_key: str = ""
    contract_address: str = ""

    # Face engine the app uses: auto takes ArcFace when its (non-commercial) weights are installed, else SFace.
    face_engine: str = "auto"

    # thresholds
    face_cosine_threshold: float = 0.363
    # True only when FACE_COSINE_THRESHOLD was set explicitly; otherwise each engine's
    # own benchmarked default applies (cosine scales differ between models).
    face_threshold_explicit: bool = False
    phash_max_distance: int = 12
    max_candidates: int = 1500  # of one search; a famous person brings back about a thousand pages

    # record signing (Ed25519 PEM) and OpenTimestamps; both optional, both off by default
    signing_key_file: str = ""
    ots_calendars: str = ""  # comma-separated; empty = the public defaults
    ots_explorers: str = ""  # comma-separated block-explorer API bases; empty = the public defaults
    # PEM bundle of C2PA trust anchors (e.g. the official C2PA Trust List, downloaded by you). Empty = nothing
    # is ever reported as a trusted signer.
    c2pa_trust_anchors_file: str = ""

    # Address of the standalone verifier page printed on certificates; empty = not printed.
    verifier_url: str = ""

    # local evidence retention: 0 = keep forever (purge manually with
    # 'purge-evidence'); N > 0 = 'purge-evidence' defaults to N days
    evidence_retention_days: int = 0

    # paths
    models_path: Path | None = None
    """Optional override for the model directory (used by the local web app so
    per-job temporary roots can still find the shared model weights)."""

    data_path: Path | None = None
    """Where the library (records, originals, signing key) lives; see :attr:`data_dir`."""

    root: Path = PROJECT_ROOT
    """Base directory for models/, output/ and evidence/.

    Defaults to the repository root, or to the library folder in the Windows app.
    Override with PROJECT_DIR to keep generated artefacts outside the source tree
    (and so that tests can run without writing into the repository).
    """

    @property
    def models_dir(self) -> Path:
        """Where the face models are. The Windows app brings its own; models put next to the locker come first."""
        own = self.models_path or (self.root / "models")
        if PACKAGED and not any(own.glob("*.onnx")):
            return PROJECT_ROOT / "models"
        return own

    @property
    def data_dir(self) -> Path:
        """The library folder. ``load_settings`` points it at ``~/.faceproof`` so that personal data
        never sits inside a source checkout; code that builds Settings by hand gets ``root/data``."""
        return self.data_path or (self.root / "data")

    @property
    def signing_key_path(self) -> Path | None:
        """The Ed25519 key to sign with: SIGNING_KEY_FILE, else the key created in the library, else None."""
        if self.signing_key_file:
            return Path(self.signing_key_file)
        created = self.data_dir / "keys" / "signing-key.pem"
        return created if created.is_file() else None

    @property
    def search_key_path(self) -> Path:
        """Where the app keeps a SerpApi key that was typed into it. SERPAPI_KEY wins over this file."""
        return self.data_dir / "keys" / "serpapi-key.txt"

    def save_search_key(self, key: str) -> None:
        """Remember a SerpApi key for this and later runs. An empty key forgets it."""
        key = key.strip()
        if key and not (16 <= len(key) <= 128 and key.isascii() and key.isalnum()):
            raise ConfigError("That does not look like a SerpApi key: it is one long word of letters and digits.")
        path = self.search_key_path
        if key:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(key, encoding="ascii")
            path.chmod(0o600)
        else:
            path.unlink(missing_ok=True)
        self.serpapi_key = key

    @property
    def output_dir(self) -> Path:
        return self.root / "output"

    @property
    def evidence_dir(self) -> Path:
        return self.root / "evidence"

    def tx_url(self, tx_hash: str) -> str:
        return f"{self.explorer_base.rstrip('/')}/tx/{tx_hash}"

    def address_url(self, address: str) -> str:
        return f"{self.explorer_base.rstrip('/')}/address/{address}"

    def validate(self) -> None:
        """Reject nonsensical numeric settings with an actionable message."""
        import math

        if not (math.isfinite(self.face_cosine_threshold) and -1.0 < self.face_cosine_threshold <= 1.0):
            raise ConfigError(
                f"FACE_COSINE_THRESHOLD must be in (-1, 1], got {self.face_cosine_threshold}"
            )
        if not 0 <= self.phash_max_distance <= 64:
            raise ConfigError(
                f"PHASH_MAX_DISTANCE must be between 0 and 64, got {self.phash_max_distance}"
            )
        if not 1 <= self.max_candidates <= 3000:
            raise ConfigError(f"MAX_CANDIDATES must be 1-3000, got {self.max_candidates}")
        if self.chain_id <= 0:
            raise ConfigError(f"CHAIN_ID must be positive, got {self.chain_id}")
        if self.evidence_retention_days < 0:
            raise ConfigError("EVIDENCE_RETENTION_DAYS must be >= 0")
        if self.contract_address:
            import re

            if not re.fullmatch(r"0x[0-9a-fA-F]{40}", self.contract_address):
                raise ConfigError("CONTRACT_ADDRESS must be 0x followed by 40 hex digits")

    def require(self, *fields: str) -> None:
        """Fail fast with an actionable message if a needed field is unset."""
        missing = [f for f in fields if not getattr(self, f, "")]
        if missing:
            env_names = ", ".join(f.upper() for f in missing)
            raise ConfigError(
                f"missing required configuration: {env_names}. "
                "Copy .env.example to .env and fill these in "
                "(see README > Environment Variables)."
            )


def _data_dir() -> Path:
    return Path(_env("FACEPROOF_DATA_DIR") or "~/.faceproof").expanduser().resolve()


# .env.example came with these two filled in before 3.0, so every .env copied from it still holds them. They were the
# defaults of another face engine and of a search that asked one question; nobody chose them.
_OLD_TEMPLATE = {"FACE_COSINE_THRESHOLD": "0.363", "MAX_CANDIDATES": "25"}


def load_settings(dotenv_path: str | Path | None = None) -> Settings:
    """Load settings from .env plus the process environment.

    Real environment variables win over .env, which is what you want when
    overriding a single value for one run. The Windows app reads .env, and looks for
    models/, in the library folder. A line that only repeats an old .env.example counts as empty.
    """
    base = _data_dir() if PACKAGED else PROJECT_ROOT
    try:
        from dotenv import dotenv_values

        for name, value in dotenv_values(dotenv_path or (base / ".env")).items():
            if value is not None and value != _OLD_TEMPLATE.get(name):
                os.environ.setdefault(name, value)
    except ImportError:
        # python-dotenv is optional; plain environment variables still work.
        pass

    settings = Settings(
        search_provider=_env("SEARCH_PROVIDER", "serpapi_lens").lower(),
        serpapi_key=_env("SERPAPI_KEY"),
        tineye_api_key=_env("TINEYE_API_KEY"),
        fixture_path=_env("FIXTURE_PATH"),
        chain_name=_env("CHAIN_NAME", "base-sepolia"),
        chain_id=_env_int("CHAIN_ID", 84532),
        rpc_url=_env("RPC_URL", "https://sepolia.base.org"),
        explorer_base=_env("EXPLORER_BASE", "https://sepolia.basescan.org"),
        private_key=_env("PRIVATE_KEY"),
        contract_address=_env("CONTRACT_ADDRESS"),
        face_engine=_env("FACE_ENGINE", "auto").lower(),
        face_cosine_threshold=_env_float("FACE_COSINE_THRESHOLD", 0.363),
        face_threshold_explicit=bool(_env("FACE_COSINE_THRESHOLD")),
        phash_max_distance=_env_int("PHASH_MAX_DISTANCE", 12),
        max_candidates=_env_int("MAX_CANDIDATES", 1500),
        evidence_retention_days=_env_int("EVIDENCE_RETENTION_DAYS", 0),
        signing_key_file=_env("SIGNING_KEY_FILE"),
        ots_calendars=_env("OTS_CALENDARS"),
        ots_explorers=_env("OTS_EXPLORERS"),
        c2pa_trust_anchors_file=_env("C2PA_TRUST_ANCHORS_FILE"),
        verifier_url=_env("VERIFIER_URL", DEFAULT_VERIFIER_URL),
        models_path=Path(_env("MODELS_DIR")).expanduser().resolve() if _env("MODELS_DIR") else None,
        data_path=_data_dir(),
        root=Path(_env("PROJECT_DIR")).expanduser().resolve() if _env("PROJECT_DIR") else base,
    )
    if not settings.serpapi_key and settings.search_key_path.is_file():
        settings.serpapi_key = settings.search_key_path.read_text(encoding="ascii", errors="ignore").strip()
    return settings
