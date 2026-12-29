from __future__ import annotations

import os
from urllib.parse import urlparse

from dotenv import load_dotenv

load_dotenv()


def _normalize_s3_endpoint(raw: str) -> tuple[str, bool]:
    cleaned = raw.strip()
    if not cleaned:
        return "", True
    if cleaned.startswith("http://") or cleaned.startswith("https://"):
        parsed = urlparse(cleaned)
        return parsed.netloc, parsed.scheme == "https"
    return cleaned, (os.getenv("MINIO_SECURE", "true").strip().lower() != "false")


RAW_ENDPOINT = (os.getenv("R2_ENDPOINT") or os.getenv("MINIO_ENDPOINT") or "").strip()
ACCESS_KEY = (os.getenv("R2_ACCESS_KEY_ID") or os.getenv("MINIO_USER") or "").strip()
SECRET_KEY = (os.getenv("R2_SECRET_ACCESS_KEY") or os.getenv("MINIO_PASSWORD") or "").strip()
OBJECT_STORAGE_BUCKET = (os.getenv("R2_BUCKET") or os.getenv("MINIO_BUCKET") or "").strip()

ENDPOINT_HOST, ENDPOINT_SECURE = _normalize_s3_endpoint(RAW_ENDPOINT)

if ENDPOINT_HOST and ACCESS_KEY and SECRET_KEY:
    try:
        from minio import Minio

        minio_client = Minio(
            ENDPOINT_HOST,
            access_key=ACCESS_KEY,
            secret_key=SECRET_KEY,
            secure=ENDPOINT_SECURE,
            region=os.getenv("R2_REGION", "auto"),
        )
    except ImportError:
        minio_client = None
else:
    minio_client = None
