from __future__ import annotations

import asyncio
import io
import os
import uuid
from datetime import datetime, UTC
from typing import Any, Dict, List, Optional

from fastapi import HTTPException, UploadFile

from common.enums.task_status import TaskStatus
from common.task_list import TASK_LIST
from config.db.mongo_task_submission_collection import task_submission_collection
from config.db.mongo_users_collection import users_collection
from config.log.logger import logger
from config.minio.minio_client import minio_client
from service.auth.login import (
    handle_user_login_and_registration,
    resolve_user_local_date,
    sync_user_daily_state,
)

MAX_IMAGE_BYTES = 10 * 1024 * 1024  # 10 MB
TupleResult = tuple[Optional[str], Optional[tuple[str, str, str]]]


def _upload_to_minio_sync(bucket: str, object_name: str, data: bytes, content_type: str) -> None:
    minio_client.put_object(
        bucket,
        object_name,
        data=io.BytesIO(data),
        length=len(data),
        content_type=content_type,
    )


def _remove_from_minio_sync(bucket: str, object_name: str) -> None:
    minio_client.remove_object(bucket, object_name)


def _upload_to_firebase_sync(object_name: str, data: bytes, content_type: str) -> str:
    from firebase_admin import storage as firebase_storage

    bucket = firebase_storage.bucket()
    blob = bucket.blob(f"task_submissions/{object_name}")
    blob.upload_from_string(data, content_type=content_type)
    return blob.name


def _remove_from_firebase_sync(blob_path: str) -> None:
    from firebase_admin import storage as firebase_storage

    bucket = firebase_storage.bucket()
    bucket.blob(blob_path).delete()


async def _store_optional_image(
    uid: str,
    image: Optional[UploadFile],
) -> TupleResult:
    """Uploads optional image to MinIO (if configured) or Firebase Storage (if available)."""
    if image is None or not image.filename:
        return None, None

    image_bytes = await image.read()
    if not image_bytes:
        return None, None

    if len(image_bytes) > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=413, detail="Image too large (maximum 10 MB).")

    safe_filename = os.path.basename(image.filename) or "upload.jpg"
    object_name = f"{uid}_{uuid.uuid4().hex}_{safe_filename}"
    content_type = image.content_type or "image/jpeg"
    minio_bucket = (os.getenv("MINIO_BUCKET") or "").strip()

    if minio_client is not None and minio_bucket:
        try:
            await asyncio.to_thread(
                _upload_to_minio_sync,
                minio_bucket,
                object_name,
                image_bytes,
                content_type,
            )
            return object_name, ("minio", minio_bucket, object_name)
        except Exception:
            logger.exception("MinIO image upload failed")
            raise HTTPException(status_code=500, detail="Image upload failed")

    try:
        import firebase_admin

        has_firebase_app = bool(firebase_admin._apps)
    except ImportError:
        has_firebase_app = False

    if has_firebase_app:
        try:
            blob_path = await asyncio.to_thread(
                _upload_to_firebase_sync,
                object_name,
                image_bytes,
                content_type,
            )
            return blob_path, ("firebase", "", blob_path)
        except Exception as exc:
            logger.warning(
                f"Firebase Storage not enabled or unreachable ({exc}); "
                "proceeding with task completion record in MongoDB."
            )

    return object_name, None


async def _cleanup_uploaded_image(cleanup_info: Optional[tuple[str, str, str]]) -> None:
    if not cleanup_info:
        return
    backend_kind, bucket_name, obj_path = cleanup_info
    try:
        if backend_kind == "minio" and minio_client is not None:
            await asyncio.to_thread(_remove_from_minio_sync, bucket_name, obj_path)
        elif backend_kind == "firebase":
            await asyncio.to_thread(_remove_from_firebase_sync, obj_path)
    except Exception as exc:
        logger.warning(f"Failed to clean up orphaned image {obj_path}: {exc}")


async def submit_task_service(
    user_data: Dict[str, Any],
    msg: str = "",
    image: Optional[UploadFile] = None,
    tz_offset_minutes: Optional[int] = None,
    tz_name: Optional[str] = None,
    now_utc: Optional[datetime] = None,
) -> Dict[str, Any]:
    uid = user_data["uid"]
    now = now_utc or datetime.now(UTC)
    local_today = resolve_user_local_date(
        tz_offset_minutes=tz_offset_minutes,
        tz_name=tz_name,
        now_utc=now,
    )

    user = await users_collection.find_one({"uid": uid}, {"_id": 0})
    if not user:
        user = await handle_user_login_and_registration(
            user_data,
            tz_offset_minutes=tz_offset_minutes,
            tz_name=tz_name,
            now_utc=now,
        )
    else:
        user, rollover_payload = sync_user_daily_state(
            user,
            local_today=local_today,
            tz_offset_minutes=tz_offset_minutes,
        )
        if rollover_payload:
            await users_collection.update_one({"uid": uid}, {"$set": rollover_payload})

    if user["cur_task_status"] == TaskStatus.DONE.value:
        raise HTTPException(
            status_code=400,
            detail="You have already completed today's task. Come back tomorrow!",
        )

    image_name, cleanup_info = await _store_optional_image(uid, image)
    task_id = int(user["cur_task_id"])
    cleaned_msg = (msg or "").strip()

    try:
        await task_submission_collection.insert_one({
            "uid": uid,
            "task_id": task_id,
            "task": TASK_LIST.get(task_id, ""),
            "image_name": image_name,
            "details": cleaned_msg,
            "local_date": local_today.isoformat(),
            "created_at": now,
        })

        new_cur_streak = int(user.get("cur_streak", 0)) + 1
        new_max_streak = max(new_cur_streak, int(user.get("max_streak", 0)))
        new_fish_coins = int(user.get("fish_coins", 0)) + 1

        result = await users_collection.update_one(
            {
                "uid": uid,
                "cur_task_status": TaskStatus.NOT_DONE.value,
            },
            {
                "$set": {
                    "cur_task_status": TaskStatus.DONE.value,
                    "cur_streak": new_cur_streak,
                    "max_streak": new_max_streak,
                    "cur_task_local_date": local_today.isoformat(),
                    "last_completed_local_date": local_today.isoformat(),
                },
                "$inc": {"fish_coins": 1},
            },
        )

        if result.modified_count != 1:
            raise RuntimeError("Concurrent submission detected or user state changed.")

        return {
            "status": "success",
            "fish_coins": new_fish_coins,
            "cur_streak": new_cur_streak,
            "streak": new_cur_streak,
            "max_streak": new_max_streak,
            "cur_task_id": task_id,
            "cur_task_status": TaskStatus.DONE.value,
        }

    except HTTPException:
        await _cleanup_uploaded_image(cleanup_info)
        raise
    except Exception:
        logger.exception("Task submission failed, reverting image if uploaded")
        await _cleanup_uploaded_image(cleanup_info)
        raise HTTPException(status_code=500, detail="Task submission failed")


async def get_user_task_history(
    user_data: Dict[str, Any],
    tz_offset_minutes: Optional[int] = None,
    tz_name: Optional[str] = None,
) -> Dict[str, Any]:
    """Returns today's active task + the user's completed submission history in 1 request."""
    user = await handle_user_login_and_registration(
        user_data,
        tz_offset_minutes=tz_offset_minutes,
        tz_name=tz_name,
    )
    uid = user["uid"]
    cur_task_id = int(user.get("cur_task_id", 0))

    raw_submissions: List[Dict[str, Any]] = await (
        task_submission_collection.find({"uid": uid}, {"_id": 0})
        .sort("created_at", -1)
        .limit(100)
        .to_list(length=100)
    )

    submissions = []
    for item in raw_submissions:
        tid = int(item.get("task_id", 0))
        submissions.append({
            "task_id": tid,
            "task": item.get("task") or TASK_LIST.get(tid, ""),
            "details": item.get("details") or "",
            "has_image": bool(item.get("image_name")),
            "local_date": item.get("local_date"),
            "created_at": item.get("created_at"),
        })

    return {
        "cur_task_id": cur_task_id,
        "cur_task": TASK_LIST.get(cur_task_id, ""),
        "cur_task_status": user.get("cur_task_status", TaskStatus.NOT_DONE.value),
        "cur_task_local_date": user.get("cur_task_local_date"),
        "submissions": submissions,
    }
