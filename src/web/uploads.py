"""Upload limits shared by every route that accepts a file."""

from __future__ import annotations

from fastapi import HTTPException, UploadFile

__all__ = ["MAX_UPLOAD_BYTES", "max_upload_bytes", "read_limited"]

# Large enough for a full-size camera JPEG. Decoded size is bounded separately (50 megapixels).
MAX_UPLOAD_BYTES = 50 * 1024 * 1024


def max_upload_bytes() -> int:
    return MAX_UPLOAD_BYTES


async def read_limited(upload: UploadFile, limit: int, what: str) -> bytes:
    data = await upload.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, f"{what} is larger than {limit // (1024 * 1024)} MB")
    if not data:
        raise HTTPException(422, f"{what} is empty")
    return data
