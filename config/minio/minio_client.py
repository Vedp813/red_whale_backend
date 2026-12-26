import os
from dotenv import load_dotenv

load_dotenv()

MINIO_ENDPOINT = (os.getenv("MINIO_ENDPOINT") or "").strip()
MINIO_USER = (os.getenv("MINIO_USER") or "").strip()
MINIO_PASSWORD = (os.getenv("MINIO_PASSWORD") or "").strip()
MINIO_SECURE = (os.getenv("MINIO_SECURE", "true").strip().lower() != "false")

if MINIO_ENDPOINT and MINIO_USER and MINIO_PASSWORD:
    from minio import Minio

    minio_client = Minio(
        MINIO_ENDPOINT,
        access_key=MINIO_USER,
        secret_key=MINIO_PASSWORD,
        secure=MINIO_SECURE,
    )
else:
    # Optional on Render: image uploads fall back to Firebase Storage or metadata-only submission
    minio_client = None
