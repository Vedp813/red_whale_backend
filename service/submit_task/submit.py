from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from typing import Any, Dict, List, Optional

from fastapi import HTTPException, UploadFile, status

from common.enums.task_status import TaskStatus
from common.helper_functions.image_sanitizer import (
    MAX_UPLOAD_BYTES,
    InvalidMediaError,
    validate_and_strip_image_metadata,
)
from common.task_list import TASK_LIST, quest_for_local_date
from config.db.mongo_db import is_duplicate_key_error
from config.db.mongo_task_submission_collection import task_submission_collection
from config.db.mongo_users_collection import users_collection
from config.log.logger import logger
from service.auth.login import (
    handle_user_login_and_registration,
    sync_user_daily_state,
)
from service.auth.timezone_utils import (
    ensure_utc,
    evaluate_streak_transition,
    resolve_verified_timezone_info,
)
from service.media.media_service import (
    build_signed_media_view_url,
    persist_sanitized_media_bytes,
    verify_user_media_key_on_submit,
)
from service.wave.wave_service import (
    get_global_wave_pulse,
    record_wave_completion_and_reflection,
)


def _parse_iso_date_strict(raw: str, field_label: str = "quest_date") -> date:
    try:
        return date.fromisoformat(raw.strip())
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid {field_label} format. Expected YYYY-MM-DD.",
        )


async def _sanitize_and_store_upload_file(uid: str, image: Optional[UploadFile]) -> Optional[str]:
    """Sanitizes optional direct UploadFile (for Python unit tests / fallback) with <=5 MB cap & EXIF stripping."""
    if image is None or not image.filename:
        return None

    raw_bytes = await image.read(MAX_UPLOAD_BYTES + 1)
    if not raw_bytes:
        return None
    if len(raw_bytes) > MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="Image exceeds 5 MB maximum upload limit.",
        )

    try:
        sanitized_bytes, verified_mime = validate_and_strip_image_metadata(raw_bytes)
    except InvalidMediaError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    ext = "webp" if verified_mime == "image/webp" else ("png" if verified_mime == "image/png" else "jpg")
    generated_key = f"waves/{uid}/{uuid.uuid4().hex}.{ext}"
    await persist_sanitized_media_bytes(
        uid=uid,
        media_key=generated_key,
        sanitized_bytes=sanitized_bytes,
        verified_mime=verified_mime,
    )
    return generated_key


async def submit_task_service(
    user_data: Dict[str, Any],
    msg: str = "",
    image: Optional[UploadFile] = None,
    media_key: Optional[str] = None,
    idempotency_key: Optional[str] = None,
    quest_date: Optional[str] = None,
    used_gentle_swap: bool = False,
    gentle_reason: Optional[str] = None,
    share_anonymously: bool = True,
    tz_offset_minutes: Optional[int] = None,
    tz_name: Optional[str] = None,
    now_utc: Optional[datetime] = None,
) -> Dict[str, Any]:
    uid = user_data["uid"]
    now = ensure_utc(now_utc or datetime.now(UTC))
    local_today, canonical_tz, verified_tz_obj = resolve_verified_timezone_info(
        tz_name=tz_name,
        tz_offset_minutes=tz_offset_minutes,
        now_utc=now,
    )

    effective_date = _parse_iso_date_strict(quest_date) if quest_date else local_today
    if effective_date > local_today:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot submit a future daily quest ahead of local midnight.",
        )
    if (local_today - effective_date).days > 1:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Offline submission grace window has expired for that quest date.",
        )

    effective_iso = effective_date.isoformat()
    raw_idem = (idempotency_key or "").strip()
    # Namespace idempotency keys per user so cross-user strings can never collide
    cleaned_idem = f"{uid}:{raw_idem}" if raw_idem else None

    user = await users_collection.find_one({"uid": uid}, {"_id": 0})
    if not user:
        user = await handle_user_login_and_registration(
            user_data,
            tz_offset_minutes=tz_offset_minutes,
            tz_name=tz_name,
            now_utc=now,
        )
    else:
        # Roll over against `effective_date` FIRST so a 1-day offline grace sync (`effective_date == yesterday`)
        # does NOT prematurely zero out the user's existing multi-day streak against `local_today`!
        user, rollover_payload = sync_user_daily_state(
            user,
            local_today=effective_date,
            now_utc=now,
        )
        if rollover_payload:
            await users_collection.update_one({"uid": uid}, {"$set": rollover_payload})

    # 1. Check idempotent replay by idempotency_key (must match BOTH uid AND effective_iso!)
    if cleaned_idem:
        existing_by_idem = await task_submission_collection.find_one(
            {"idempotency_key": cleaned_idem},
            {"_id": 0},
        )
        if existing_by_idem:
            if existing_by_idem.get("uid") != uid or existing_by_idem.get("local_date") != effective_iso:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Idempotency key was already used for a different quest date.",
                )
            # Ensure user state reflects `local_today` on response
            user, _ = sync_user_daily_state(user, local_today=local_today, now_utc=now)
            pulse = await get_global_wave_pulse(local_date_override=effective_date, viewer_uid=uid)
            return {
                "status": "success",
                "idempotent_replay": True,
                "fish_coins": int(user.get("fish_coins", 0)),
                "cur_streak": int(user.get("cur_streak", 0)),
                "streak": int(user.get("cur_streak", 0)),
                "max_streak": int(user.get("max_streak", 0)),
                "buoy_shields": int(user.get("buoy_shields", 0)),
                "used_buoy_shield": False,
                "cur_task_id": int(user.get("cur_task_id", 0)),
                "cur_task_status": user.get("cur_task_status", TaskStatus.DONE.value),
                "quest_date": effective_iso,
                "global_wave_pulse": pulse,
            }

    # 2. Reject non-idempotent duplicate submission on the same calendar date
    existing_same_day = await task_submission_collection.find_one(
        {"uid": uid, "local_date": effective_iso},
        {"_id": 0},
    )
    if existing_same_day is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="You have already completed today's task. Come back tomorrow!",
        )

    # 3. Evaluate anti-cheat timezone streak transition, 14h cooldown, 36h travel grace & Buoy Shield
    raw_prev_date = user.get("last_completed_local_date")
    prev_local_date = date.fromisoformat(raw_prev_date) if isinstance(raw_prev_date, str) and raw_prev_date else None
    raw_prev_utc = user.get("last_completed_at_utc")
    prev_submitted_utc = ensure_utc(raw_prev_utc) if raw_prev_utc is not None else None

    new_cur_streak, remaining_shields, used_shield = evaluate_streak_transition(
        prev_local_date=prev_local_date,
        prev_submitted_utc=prev_submitted_utc,
        new_local_date=effective_date,
        now_utc=now,
        current_streak=int(user.get("cur_streak", 0)),
        buoy_shields=int(user.get("buoy_shields", 0)),
    )

    # 4. Validate pre-signed media_key ownership & EXIF sanitization (or sanitize direct test UploadFile)
    verified_media_key = await verify_user_media_key_on_submit(uid, media_key)
    if verified_media_key is None and image is not None:
        verified_media_key = await _sanitize_and_store_upload_file(uid, image)

    quest_entry = quest_for_local_date(effective_date)
    task_id = int(quest_entry["task_id"])
    chosen_task_text = quest_entry["gentle_task"] if used_gentle_swap else quest_entry["task"]
    cleaned_msg = (msg or "").strip()[:1000]
    final_idem = cleaned_idem or f"sub-{uid}-{effective_iso}"

    try:
        await task_submission_collection.insert_one(
            {
                "uid": uid,
                "task_id": task_id,
                "task": chosen_task_text,
                "used_gentle_swap": bool(used_gentle_swap),
                "gentle_reason": (gentle_reason or "").strip()[:64] or None,
                "image_name": verified_media_key,
                "media_key": verified_media_key,
                "details": cleaned_msg,
                "local_date": effective_iso,
                "timezone": canonical_tz,
                "idempotency_key": final_idem,
                "created_at": now,
            }
        )
    except Exception as exc:
        if is_duplicate_key_error(exc):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="You have already completed today's task. Come back tomorrow!",
            )
        raise

    new_max_streak = max(new_cur_streak, int(user.get("max_streak", 0)))
    new_fish_coins = int(user.get("fish_coins", 0)) + 1
    is_today = effective_date == local_today
    today_quest_entry = quest_for_local_date(local_today)
    new_status = TaskStatus.DONE.value if is_today else TaskStatus.NOT_DONE.value

    # When syncing yesterday's offline wave (`effective_date < local_today`), anchor `last_completed_at_utc`
    # to the end of yesterday in the user's verified local timezone so they aren't locked out of completing
    # today's live quest later in the day by a 14h cooldown from the morning sync timestamp!
    if is_today:
        recorded_completed_utc = now
    else:
        end_of_effective_local = datetime(
            effective_date.year,
            effective_date.month,
            effective_date.day,
            23,
            59,
            59,
            tzinfo=verified_tz_obj,
        ).astimezone(UTC)
        recorded_completed_utc = min(now, end_of_effective_local)

    try:
        await users_collection.update_one(
            {"uid": uid},
            {
                "$set": {
                    "cur_task_id": int(today_quest_entry["task_id"]),
                    "cur_task_status": new_status,
                    "cur_streak": new_cur_streak,
                    "max_streak": new_max_streak,
                    "buoy_shields": remaining_shields,
                    "cur_task_local_date": local_today.isoformat(),
                    "last_completed_local_date": effective_iso,
                    "last_completed_at_utc": recorded_completed_utc,
                    "last_timezone": canonical_tz,
                },
                "$inc": {"fish_coins": 1},
            },
        )

        await record_wave_completion_and_reflection(
            uid=uid,
            local_today=effective_date,
            reflection_note=cleaned_msg,
            share_anonymously=share_anonymously,
            now_utc=now,
        )
        pulse = await get_global_wave_pulse(local_date_override=effective_date, viewer_uid=uid)

        return {
            "status": "success",
            "idempotent_replay": False,
            "fish_coins": new_fish_coins,
            "cur_streak": new_cur_streak,
            "streak": new_cur_streak,
            "max_streak": new_max_streak,
            "buoy_shields": remaining_shields,
            "used_buoy_shield": used_shield,
            "cur_task_id": int(today_quest_entry["task_id"]),
            "cur_task_status": new_status,
            "quest_date": effective_iso,
            "used_gentle_swap": bool(used_gentle_swap),
            "global_wave_pulse": pulse,
        }
    except HTTPException:
        raise
    except Exception:
        logger.exception("Task submission failed")
        raise HTTPException(status_code=500, detail="Task submission failed")


async def get_user_task_history(
    user_data: Dict[str, Any],
    tz_offset_minutes: Optional[int] = None,
    tz_name: Optional[str] = None,
    cursor: Optional[str] = None,
    limit: int = 20,
) -> Dict[str, Any]:
    """Returns today's active quest pair + total count + cursor-paginated submission history."""
    safe_limit = max(1, min(50, int(limit)))
    if cursor is not None and cursor.strip():
        _parse_iso_date_strict(cursor.strip(), field_label="cursor")

    user = await handle_user_login_and_registration(
        user_data,
        tz_offset_minutes=tz_offset_minutes,
        tz_name=tz_name,
    )
    uid = user["uid"]
    local_iso = user.get("cur_task_local_date") or datetime.now(UTC).date().isoformat()
    today_quest = quest_for_local_date(date.fromisoformat(local_iso))

    total_completed = await task_submission_collection.count_documents({"uid": uid})

    query: Dict[str, Any] = {"uid": uid}
    if cursor and cursor.strip():
        query["local_date"] = {"$lt": cursor.strip()}

    raw_submissions: List[Dict[str, Any]] = await (
        task_submission_collection.find(query, {"_id": 0})
        .sort("local_date", -1)
        .limit(safe_limit + 1)
        .to_list(length=safe_limit + 1)
    )

    has_more = len(raw_submissions) > safe_limit
    page_docs = raw_submissions[:safe_limit]

    submissions: List[Dict[str, Any]] = []
    for item in page_docs:
        tid = int(item.get("task_id", 0))
        m_key = item.get("media_key") or item.get("image_name")
        signed_url = await build_signed_media_view_url(m_key)
        submissions.append(
            {
                "task_id": tid,
                "task": item.get("task") or TASK_LIST.get(tid, ""),
                "details": item.get("details") or "",
                "used_gentle_swap": bool(item.get("used_gentle_swap", False)),
                "has_image": bool(m_key),
                "image_url": signed_url,
                "local_date": item.get("local_date"),
                "created_at": item.get("created_at"),
            }
        )

    next_cursor = submissions[-1]["local_date"] if (has_more and submissions) else None

    return {
        "cur_task_id": int(today_quest["task_id"]),
        "cur_task": today_quest["task"],
        "cur_gentle_task": today_quest["gentle_task"],
        "cur_task_status": user.get("cur_task_status", TaskStatus.NOT_DONE.value),
        "cur_task_local_date": local_iso,
        "total_completed": total_completed,
        "submissions": submissions,
        "next_cursor": next_cursor,
        "has_more": has_more,
    }
