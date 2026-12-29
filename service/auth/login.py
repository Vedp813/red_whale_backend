from __future__ import annotations

import hashlib
import hmac
import os
import re
import uuid
from datetime import UTC, date, datetime
from typing import Any, Dict, Optional, Tuple

from fastapi import HTTPException, status

from common.enums.task_status import TaskStatus
from common.helper_functions.moderation import is_safe_anonymous_reflection
from common.task_list import quest_for_local_date
from config.db.mongo_db import DuplicateKeyError
from config.db.mongo_task_submission_collection import task_submission_collection
from config.db.mongo_users_collection import users_collection
from config.db.mongo_wave_collections import (
    media_uploads_collection,
    reflections_collection,
    wave_counters_collection,
)
from config.log.logger import logger
from service.auth.auth import create_email_jwt
from service.auth.timezone_utils import (
    MAX_UTC_TRAVEL_GRACE_WINDOW,
    ensure_utc,
    resolve_verified_local_date,
)

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_PBKDF2_ITERATIONS = 200_000


def resolve_user_local_date(
    tz_offset_minutes: Optional[int] = None,
    tz_name: Optional[str] = None,
    now_utc: Optional[datetime] = None,
) -> date:
    """Backward-compatible wrapper returning the validated local date."""
    local_day, _ = resolve_verified_local_date(
        tz_name=tz_name,
        tz_offset_minutes=tz_offset_minutes,
        now_utc=now_utc,
    )
    return local_day


def _default_sanctuary_fields(existing: Dict[str, Any]) -> Dict[str, Any]:
    """Backfills v2.0 Ocean Sanctuary fields on legacy v1.0 user records."""
    patch: Dict[str, Any] = {}
    if "buoy_shields" not in existing:
        patch["buoy_shields"] = 0
    if "unlocked_themes" not in existing:
        patch["unlocked_themes"] = ["classic_deep"]
    if "active_theme" not in existing:
        patch["active_theme"] = "classic_deep"
    if "unlocked_companions" not in existing:
        patch["unlocked_companions"] = []
    if "active_companion" not in existing:
        patch["active_companion"] = None
    return patch


def _parse_iso_date(val: Any) -> Optional[date]:
    if isinstance(val, str) and val.strip():
        try:
            return date.fromisoformat(val.strip())
        except ValueError:
            return None
    return None


def sync_user_daily_state(
    existing_user: Dict[str, Any],
    local_today: date,
    now_utc: Optional[datetime] = None,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """
    Synchronizes the user's daily quest pointer and active display streak to `local_today`.
    Preserves streak across consecutive days, 36h Travel Grace Window, or an active Streak Buoy Shield.
    """
    now = ensure_utc(now_utc or datetime.now(UTC))
    today_iso = local_today.isoformat()
    today_quest = quest_for_local_date(local_today)
    today_task_id = int(today_quest["task_id"])

    update_payload = _default_sanctuary_fields(existing_user)
    if update_payload:
        existing_user.update(update_payload)

    last_completed_date = _parse_iso_date(existing_user.get("last_completed_local_date"))
    raw_last_utc = existing_user.get("last_completed_at_utc")
    last_completed_utc = ensure_utc(raw_last_utc) if raw_last_utc is not None else None
    cur_streak = int(existing_user.get("cur_streak", 0))
    buoy_shields = int(existing_user.get("buoy_shields", 0))

    # Backfill legacy v1.0 users who had cur_task_status == DONE without last_completed_local_date
    if last_completed_date is None and existing_user.get("cur_task_status") == TaskStatus.DONE.value:
        legacy_assigned = _parse_iso_date(existing_user.get("cur_task_local_date"))
        if legacy_assigned is not None:
            last_completed_date = legacy_assigned
            existing_user["last_completed_local_date"] = legacy_assigned.isoformat()
            update_payload["last_completed_local_date"] = legacy_assigned.isoformat()

    if last_completed_date is not None and last_completed_date >= local_today:
        desired_status = TaskStatus.DONE.value
        desired_streak = cur_streak
    else:
        desired_status = TaskStatus.NOT_DONE.value
        if last_completed_date is None:
            desired_streak = 0
        else:
            day_delta = (local_today - last_completed_date).days
            if day_delta <= 1:
                desired_streak = cur_streak
            elif day_delta == 2 and (
                (last_completed_utc is not None and (now - last_completed_utc) <= MAX_UTC_TRAVEL_GRACE_WINDOW)
                or buoy_shields > 0
            ):
                desired_streak = cur_streak
            else:
                desired_streak = 0

    unlock_dt = datetime(local_today.year, local_today.month, local_today.day, tzinfo=UTC)

    desired_fields = {
        "cur_task_id": today_task_id,
        "cur_task_status": desired_status,
        "cur_streak": desired_streak,
        "cur_task_local_date": today_iso,
        "task_unlock_date": unlock_dt,
    }

    for k, v in desired_fields.items():
        if existing_user.get(k) != v:
            existing_user[k] = v
            update_payload[k] = v

    return existing_user, update_payload


def _sanitize_public_user(user_doc: Dict[str, Any]) -> Dict[str, Any]:
    clean = dict(user_doc)
    clean.pop("_id", None)
    clean.pop("password_hash", None)
    clean.pop("password_salt", None)
    return clean


async def _apply_optional_guest_merge(
    user_doc: Dict[str, Any],
    guest_merge: Optional[Dict[str, Any]],
    local_today: date,
    now_utc: datetime,
) -> Dict[str, Any]:
    """
    Idempotently merges a Guest user's first local quest completion when they create/sign into an account,
    so their hard-earned first +1 Fish Coin and 1-Day Streak are preserved forever!
    """
    if not guest_merge:
        return user_doc

    uid = user_doc["uid"]
    today_iso = local_today.isoformat()
    requested_date = (guest_merge.get("quest_date") or today_iso).strip()
    if requested_date != today_iso:
        return user_doc

    if user_doc.get("cur_task_status") == TaskStatus.DONE.value:
        return user_doc

    existing_sub = await task_submission_collection.find_one(
        {"uid": uid, "local_date": today_iso},
        {"_id": 0},
    )
    if existing_sub is not None:
        return user_doc

    quest = quest_for_local_date(local_today)
    used_gentle = bool(guest_merge.get("used_gentle_swap", False))
    chosen_task = quest["gentle_task"] if used_gentle else quest["task"]
    note = str(guest_merge.get("reflection_note") or "").strip()[:500]
    idem_key = str(guest_merge.get("idempotency_key") or f"guest-merge-{uid}-{today_iso}").strip()

    try:
        await task_submission_collection.insert_one(
            {
                "uid": uid,
                "task_id": int(quest["task_id"]),
                "task": chosen_task,
                "used_gentle_swap": used_gentle,
                "gentle_reason": guest_merge.get("gentle_reason"),
                "image_name": None,
                "media_key": None,
                "details": note,
                "local_date": today_iso,
                "idempotency_key": idem_key,
                "created_at": now_utc,
            }
        )
    except DuplicateKeyError:
        return user_doc

    new_streak = max(1, int(user_doc.get("cur_streak", 0)) + 1)
    new_max = max(new_streak, int(user_doc.get("max_streak", 0)))
    new_coins = int(user_doc.get("fish_coins", 0)) + 1

    patch = {
        "cur_task_status": TaskStatus.DONE.value,
        "cur_streak": new_streak,
        "max_streak": new_max,
        "fish_coins": new_coins,
        "cur_task_local_date": today_iso,
        "last_completed_local_date": today_iso,
        "last_completed_at_utc": now_utc,
    }
    await users_collection.update_one({"uid": uid}, {"$set": patch})
    user_doc.update(patch)

    await wave_counters_collection.update_one(
        {"local_date": today_iso},
        {"$inc": {"completed_count": 1}},
        upsert=True,
    )

    is_safe, clean_reflection = is_safe_anonymous_reflection(note)
    if is_safe:
        await reflections_collection.insert_one(
            {
                "reflection_id": uuid.uuid4().hex[:16],
                "local_date": today_iso,
                "uid_hash": hashlib.sha256(uid.encode("utf-8")).hexdigest()[:16],
                "text": clean_reflection,
                "ripples_count": 1,
                "reports_count": 0,
                "moderation_status": "approved",
                "created_at": now_utc,
            }
        )

    return user_doc


async def handle_user_login_and_registration(
    user_data: Dict[str, Any],
    tz_offset_minutes: Optional[int] = None,
    tz_name: Optional[str] = None,
    now_utc: Optional[datetime] = None,
    guest_merge: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    uid = user_data.get("uid")
    if not uid:
        logger.error("Auth token missing UID.")
        raise ValueError("Invalid token: UID is missing.")

    now = ensure_utc(now_utc or datetime.now(UTC))
    local_today, canonical_tz = resolve_verified_local_date(
        tz_name=tz_name,
        tz_offset_minutes=tz_offset_minutes,
        now_utc=now,
    )
    today_quest = quest_for_local_date(local_today)

    try:
        existing_user = await users_collection.find_one({"uid": uid}, {"_id": 0})

        if existing_user:
            existing_user, update_payload = sync_user_daily_state(
                existing_user,
                local_today=local_today,
                now_utc=now,
            )
            if existing_user.get("last_timezone") != canonical_tz:
                existing_user["last_timezone"] = canonical_tz
                update_payload["last_timezone"] = canonical_tz
            if update_payload:
                await users_collection.update_one({"uid": uid}, {"$set": update_payload})
            existing_user = await _apply_optional_guest_merge(existing_user, guest_merge, local_today, now)
            return _sanitize_public_user(existing_user)

        unlock_dt = datetime(local_today.year, local_today.month, local_today.day, tzinfo=UTC)
        new_user: Dict[str, Any] = {
            "uid": uid,
            "email": user_data.get("email"),
            "display_name": user_data.get("name") or user_data.get("display_name"),
            "phone_number": user_data.get("phone_number"),
            "fish_coins": 0,
            "cur_task_id": int(today_quest["task_id"]),
            "cur_streak": 0,
            "max_streak": 0,
            "buoy_shields": 0,
            "unlocked_themes": ["classic_deep"],
            "active_theme": "classic_deep",
            "unlocked_companions": [],
            "active_companion": None,
            "cur_task_local_date": local_today.isoformat(),
            "last_completed_local_date": None,
            "last_completed_at_utc": None,
            "last_timezone": canonical_tz,
            "task_unlock_date": unlock_dt,
            "cur_task_status": TaskStatus.NOT_DONE.value,
        }

        await users_collection.insert_one(new_user)
        new_user = await _apply_optional_guest_merge(new_user, guest_merge, local_today, now)
        return _sanitize_public_user(new_user)

    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Error during user login logic")
        raise RuntimeError("Failed to process user login") from exc


def _hash_password(password: str, salt_hex: str) -> str:
    dk = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        bytes.fromhex(salt_hex),
        _PBKDF2_ITERATIONS,
    )
    return dk.hex()


async def register_email_account(
    email: str,
    password: str,
    display_name: Optional[str] = None,
    tz_offset_minutes: Optional[int] = None,
    tz_name: Optional[str] = None,
    guest_merge: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    normalized_email = (email or "").strip().lower()
    if not _EMAIL_RE.match(normalized_email):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Please enter a valid email address.")
    if len(password or "") < 8:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password must be at least 8 characters long.",
        )

    existing = await users_collection.find_one({"auth_email": normalized_email}, {"_id": 0})
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists. Please sign in instead.",
        )

    uid = f"email_{uuid.uuid4().hex[:20]}"
    salt_hex = os.urandom(16).hex()
    pw_hash = _hash_password(password, salt_hex)

    now = datetime.now(UTC)
    local_today, canonical_tz = resolve_verified_local_date(
        tz_name=tz_name,
        tz_offset_minutes=tz_offset_minutes,
        now_utc=now,
    )
    today_quest = quest_for_local_date(local_today)
    unlock_dt = datetime(local_today.year, local_today.month, local_today.day, tzinfo=UTC)
    clean_name = (display_name or normalized_email.split("@")[0]).strip()[:60]

    new_user: Dict[str, Any] = {
        "uid": uid,
        "auth_email": normalized_email,
        "email": normalized_email,
        "display_name": clean_name,
        "password_salt": salt_hex,
        "password_hash": pw_hash,
        "fish_coins": 0,
        "cur_task_id": int(today_quest["task_id"]),
        "cur_streak": 0,
        "max_streak": 0,
        "buoy_shields": 0,
        "unlocked_themes": ["classic_deep"],
        "active_theme": "classic_deep",
        "unlocked_companions": [],
        "active_companion": None,
        "cur_task_local_date": local_today.isoformat(),
        "last_completed_local_date": None,
        "last_completed_at_utc": None,
        "last_timezone": canonical_tz,
        "task_unlock_date": unlock_dt,
        "cur_task_status": TaskStatus.NOT_DONE.value,
    }
    try:
        await users_collection.insert_one(new_user)
    except DuplicateKeyError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        )

    new_user = await _apply_optional_guest_merge(new_user, guest_merge, local_today, now)
    token = create_email_jwt(uid=uid, email=normalized_email)
    return {
        "token": token,
        "user": _sanitize_public_user(new_user),
    }


async def login_email_account(
    email: str,
    password: str,
    tz_offset_minutes: Optional[int] = None,
    tz_name: Optional[str] = None,
    guest_merge: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    normalized_email = (email or "").strip().lower()
    existing = await users_collection.find_one({"auth_email": normalized_email}, {"_id": 0})
    if not existing or not existing.get("password_salt") or not existing.get("password_hash"):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    candidate_hash = _hash_password(password or "", existing["password_salt"])
    if not hmac.compare_digest(candidate_hash, existing["password_hash"]):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    profile = await handle_user_login_and_registration(
        {"uid": existing["uid"], "email": normalized_email},
        tz_offset_minutes=tz_offset_minutes,
        tz_name=tz_name,
        guest_merge=guest_merge,
    )
    token = create_email_jwt(uid=existing["uid"], email=normalized_email)
    return {
        "token": token,
        "user": profile,
    }


async def delete_user_account(uid: str) -> Dict[str, Any]:
    """Delete all backend user data, uploaded R2/MinIO/Firebase media, and Firebase Auth record."""
    from service.media.media_service import purge_all_user_media

    await purge_all_user_media(uid)
    await task_submission_collection.delete_many({"uid": uid})
    await media_uploads_collection.delete_many({"uid": uid})
    await users_collection.delete_one({"uid": uid})

    if not uid.startswith("email_"):
        try:
            from firebase_admin import auth as firebase_auth

            firebase_auth.delete_user(uid)
        except Exception as exc:
            logger.info(f"Firebase user deletion skipped/already deleted for {uid}: {exc}")

    return {"status": "deleted", "uid": uid}
