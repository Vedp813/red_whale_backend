"""
2-Step Pre-Signed Direct Media Upload & EXIF-Stripping Storage Pipeline (v2.0)
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import io
import os
import time
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Dict, Optional
from urllib.parse import quote

from fastapi import HTTPException, Request, status

from common.helper_functions.image_sanitizer import (
    MAX_UPLOAD_BYTES,
    InvalidMediaError,
    validate_and_strip_image_metadata,
)
from config.db.mongo_wave_collections import media_uploads_collection
from config.log.logger import logger
from config.minio.minio_client import OBJECT_STORAGE_BUCKET, minio_client
from service.auth.auth import get_jwt_signing_secret

PRESIGN_TTL_SECONDS = 300  # 5 minutes

_EXT_FOR_MIME = {
    "image/webp": "webp",
    "image/jpeg": "jpg",
    "image/png": "png",
}


def _sign_direct_upload_params(media_key: str, content_type: str, max_bytes: int, exp: int) -> str:
    msg = f"PUT:{media_key}:{content_type}:{max_bytes}:{exp}".encode("utf-8")
    return hmac.new(get_jwt_signing_secret(), msg, hashlib.sha256).hexdigest()


def _sign_direct_view_params(media_key: str, exp: int) -> str:
    msg = f"GET:{media_key}:{exp}".encode("utf-8")
    return hmac.new(get_jwt_signing_secret(), msg, hashlib.sha256).hexdigest()


def _presign_r2_put_sync(bucket: str, object_key: str) -> str:
    return minio_client.presigned_put_object(
        bucket,
        object_key,
        expires=timedelta(seconds=PRESIGN_TTL_SECONDS),
    )


def _presign_r2_get_sync(bucket: str, object_key: str) -> str:
    return minio_client.presigned_get_object(
        bucket,
        object_key,
        expires=timedelta(minutes=15),
    )


def _put_r2_object_sync(bucket: str, object_key: str, data: bytes, content_type: str) -> None:
    minio_client.put_object(
        bucket,
        object_key,
        data=io.BytesIO(data),
        length=len(data),
        content_type=content_type,
    )


def _get_r2_object_bytes_sync(bucket: str, object_key: str) -> bytes:
    resp = minio_client.get_object(bucket, object_key)
    try:
        return resp.read(MAX_UPLOAD_BYTES + 1)
    finally:
        resp.close()
        resp.release_conn()


def _delete_r2_object_sync(bucket: str, object_key: str) -> None:
    minio_client.remove_object(bucket, object_key)


def _upload_firebase_sync(object_key: str, data: bytes, content_type: str) -> str:
    from firebase_admin import storage as firebase_storage

    bucket = firebase_storage.bucket()
    blob = bucket.blob(object_key)
    blob.upload_from_string(data, content_type=content_type)
    return blob.name


def _delete_firebase_sync(blob_path: str) -> None:
    from firebase_admin import storage as firebase_storage

    bucket = firebase_storage.bucket()
    bucket.blob(blob_path).delete()


async def create_presigned_upload_slot(
    uid: str,
    content_type: str,
    content_length: int,
    base_url: str,
) -> Dict[str, Any]:
    if content_type not in _EXT_FOR_MIME:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unsupported content_type. Allowed: image/webp, image/jpeg, image/png.",
        )
    if content_length <= 0 or content_length > MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="Media size must be between 1 byte and 5 MB.",
        )

    ext = _EXT_FOR_MIME[content_type]
    media_key = f"waves/{uid}/{uuid.uuid4().hex}.{ext}"
    exp_ts = int(time.time()) + PRESIGN_TTL_SECONDS
    now_utc = datetime.now(UTC)

    clean_base = base_url.rstrip("/")
    storage_driver = "direct"
    if minio_client is not None and OBJECT_STORAGE_BUCKET:
        try:
            upload_url = await asyncio.to_thread(_presign_r2_put_sync, OBJECT_STORAGE_BUCKET, media_key)
            storage_driver = "r2"
        except Exception as exc:
            logger.warning(f"R2 presign fallback to signed direct PUT ({exc})")
            storage_driver = "direct"

    if storage_driver == "direct":
        sig = _sign_direct_upload_params(media_key, content_type, content_length, exp_ts)
        encoded_key = quote(media_key, safe="/")
        upload_url = (
            f"{clean_base}/api/v1/media/direct/{encoded_key}"
            f"?exp={exp_ts}&ct={quote(content_type)}&max_bytes={content_length}&sig={sig}"
        )

    await media_uploads_collection.insert_one(
        {
            "media_key": media_key,
            "uid": uid,
            "content_type": content_type,
            "max_bytes": content_length,
            "storage_driver": storage_driver,
            "public_base_url": clean_base,
            "status": "pending",
            "sanitized": False,
            "expires_at_epoch": exp_ts,
            "created_at": now_utc,
        }
    )

    return {
        "media_key": media_key,
        "upload_url": upload_url,
        "method": "PUT",
        "expires_in_seconds": PRESIGN_TTL_SECONDS,
        "required_headers": {
            "Content-Type": content_type,
        },
    }


async def receive_direct_put_upload(
    request: Request,
    media_key: str,
    exp: int,
    ct: str,
    max_bytes: int,
    sig: str,
) -> Dict[str, Any]:
    now_epoch = int(time.time())
    if exp < now_epoch:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Pre-signed upload URL has expired.")
    if max_bytes <= 0 or max_bytes > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail="Exceeds 5 MB upload cap.")

    if not sig or not sig.isascii():
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid upload URL signature.")

    expected_sig = _sign_direct_upload_params(media_key, ct, max_bytes, exp)
    if not hmac.compare_digest(expected_sig.encode("ascii"), sig.encode("ascii")):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid upload URL signature.")

    slot = await media_uploads_collection.find_one({"media_key": media_key}, {"_id": 0})
    if not slot:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Upload slot not found.")
    if slot.get("status") != "pending":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Upload slot has already been finalized and cannot be overwritten.",
        )

    buf = bytearray()
    cap = min(max_bytes, MAX_UPLOAD_BYTES)
    async for chunk in request.stream():
        buf.extend(chunk)
        if len(buf) > cap:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail="Uploaded image exceeds authorized Content-Length / 5 MB cap.",
            )

    try:
        sanitized_bytes, verified_mime = validate_and_strip_image_metadata(bytes(buf))
    except InvalidMediaError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    if verified_mime != ct:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded media format does not match declared Content-Type.",
        )

    return await persist_sanitized_media_bytes(
        uid=slot["uid"],
        media_key=media_key,
        sanitized_bytes=sanitized_bytes,
        verified_mime=verified_mime,
    )


async def persist_sanitized_media_bytes(
    uid: str,
    media_key: str,
    sanitized_bytes: bytes,
    verified_mime: str,
) -> Dict[str, Any]:
    backend_driver = "metadata_verified"
    storage_ref = media_key

    if minio_client is not None and OBJECT_STORAGE_BUCKET:
        try:
            await asyncio.to_thread(
                _put_r2_object_sync,
                OBJECT_STORAGE_BUCKET,
                media_key,
                sanitized_bytes,
                verified_mime,
            )
            backend_driver = "r2"
        except Exception as exc:
            logger.warning(f"R2 put failed ({exc}); checking Firebase fallback")

    if backend_driver == "metadata_verified":
        try:
            import firebase_admin

            if firebase_admin._apps:
                storage_ref = await asyncio.to_thread(
                    _upload_firebase_sync,
                    media_key,
                    sanitized_bytes,
                    verified_mime,
                )
                backend_driver = "firebase"
        except Exception:
            pass

    update_fields: Dict[str, Any] = {
        "uid": uid,
        "status": "verified",
        "sanitized": True,
        "verified_mime": verified_mime,
        "sanitized_size": len(sanitized_bytes),
        "storage_driver": backend_driver,
        "storage_ref": storage_ref,
        "verified_at": datetime.now(UTC),
    }
    if backend_driver == "metadata_verified":
        update_fields["storage_driver"] = "mongo_inline"
        update_fields["inline_b64"] = base64.b64encode(sanitized_bytes).decode("ascii")

    await media_uploads_collection.update_one(
        {"media_key": media_key},
        {"$set": update_fields},
        upsert=True,
    )

    return {
        "status": "uploaded",
        "media_key": media_key,
        "content_type": verified_mime,
        "size_bytes": len(sanitized_bytes),
        "exif_stripped": True,
    }


async def verify_user_media_key_on_submit(uid: str, media_key: Optional[str]) -> Optional[str]:
    """Ensures `media_key` belongs to `uid` and runs server-side R2 EXIF stripping if uploaded directly to R2."""
    if not media_key:
        return None
    cleaned = media_key.strip()
    if not cleaned:
        return None

    slot = await media_uploads_collection.find_one({"media_key": cleaned}, {"_id": 0})
    if not slot or slot.get("uid") != uid:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid or unauthorized media_key.",
        )

    if slot.get("status") in ("verified", "committed") and slot.get("sanitized"):
        await media_uploads_collection.update_one(
            {"media_key": cleaned},
            {"$set": {"status": "committed"}},
        )
        return cleaned

    if slot.get("storage_driver") == "r2" and minio_client is not None and OBJECT_STORAGE_BUCKET:
        try:
            raw_bytes = await asyncio.to_thread(_get_r2_object_bytes_sync, OBJECT_STORAGE_BUCKET, cleaned)
            sanitized_bytes, verified_mime = validate_and_strip_image_metadata(raw_bytes)
            await asyncio.to_thread(
                _put_r2_object_sync,
                OBJECT_STORAGE_BUCKET,
                cleaned,
                sanitized_bytes,
                verified_mime,
            )
            await media_uploads_collection.update_one(
                {"media_key": cleaned},
                {
                    "$set": {
                        "status": "committed",
                        "sanitized": True,
                        "verified_mime": verified_mime,
                        "sanitized_size": len(sanitized_bytes),
                    }
                },
            )
            return cleaned
        except InvalidMediaError as exc:
            await asyncio.to_thread(_delete_r2_object_sync, OBJECT_STORAGE_BUCKET, cleaned)
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="Media upload was not completed before task submission.",
    )


async def build_signed_media_view_url(media_key: Optional[str]) -> Optional[str]:
    if not media_key:
        return None
    if minio_client is not None and OBJECT_STORAGE_BUCKET:
        try:
            return await asyncio.to_thread(_presign_r2_get_sync, OBJECT_STORAGE_BUCKET, media_key)
        except Exception:
            pass

    slot = await media_uploads_collection.find_one({"media_key": media_key}, {"_id": 0})
    if not slot or not slot.get("inline_b64"):
        return None

    public_base = (
        (os.getenv("API_PUBLIC_BASE_URL") or "").strip()
        or str(slot.get("public_base_url") or "").strip()
        or "http://127.0.0.1:8000"
    ).rstrip("/")
    exp_ts = int(time.time()) + 900  # 15-minute short-lived signed view URL
    sig = _sign_direct_view_params(media_key, exp_ts)
    encoded_key = quote(media_key, safe="/")
    return f"{public_base}/api/v1/media/view/{encoded_key}?exp={exp_ts}&sig={sig}"


async def serve_signed_inline_media(media_key: str, exp: int, sig: str) -> tuple[bytes, str]:
    now_epoch = int(time.time())
    if exp < now_epoch:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Signed media URL has expired.")
    if not sig or not sig.isascii():
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid media URL signature.")

    expected_sig = _sign_direct_view_params(media_key, exp)
    if not hmac.compare_digest(expected_sig.encode("ascii"), sig.encode("ascii")):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid media URL signature.")

    slot = await media_uploads_collection.find_one({"media_key": media_key}, {"_id": 0})
    if not slot or not slot.get("inline_b64"):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Media not found.")

    raw_bytes = base64.b64decode(slot["inline_b64"])
    mime = str(slot.get("verified_mime") or "image/jpeg")
    return raw_bytes, mime


async def purge_all_user_media(uid: str) -> int:
    """Purges all R2 / MinIO / Firebase Storage objects owned by `uid` on account deletion."""
    docs = await media_uploads_collection.find({"uid": uid}, {"_id": 0}).to_list(length=5000)
    purged = 0
    for doc in docs:
        driver = doc.get("storage_driver")
        ref = doc.get("storage_ref") or doc.get("media_key")
        if not ref:
            continue
        try:
            if driver == "r2" and minio_client is not None and OBJECT_STORAGE_BUCKET:
                await asyncio.to_thread(_delete_r2_object_sync, OBJECT_STORAGE_BUCKET, ref)
                purged += 1
            elif driver == "firebase":
                await asyncio.to_thread(_delete_firebase_sync, ref)
                purged += 1
        except Exception as exc:
            logger.warning(f"Media delete warning for {ref}: {exc}")
    return purged
