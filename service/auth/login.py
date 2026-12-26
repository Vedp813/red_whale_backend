from datetime import date, datetime, timedelta, timezone, UTC
from typing import Any, Dict, Optional, Tuple
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from common.enums.task_status import TaskStatus
from common.task_list import TASK_LIST
from config.db.mongo_task_submission_collection import task_submission_collection
from config.db.mongo_users_collection import users_collection
from config.log.logger import logger


def ensure_utc(dt: datetime | str) -> datetime:
    """Normalize naive datetimes (as returned by MongoDB) or ISO strings to UTC."""
    if isinstance(dt, str):
        parsed = datetime.fromisoformat(dt.replace("Z", "+00:00"))
        return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def clamp_tz_offset_minutes(tz_offset_minutes: Optional[int]) -> int:
    """Clamp client UTC offset to valid Earth timezones (UTC-12:00 to UTC+14:00)."""
    if tz_offset_minutes is None:
        return 0
    return max(-720, min(840, int(tz_offset_minutes)))


def resolve_user_local_date(
    tz_offset_minutes: Optional[int] = None,
    tz_name: Optional[str] = None,
    now_utc: Optional[datetime] = None,
) -> date:
    """Compute the user's current local calendar date (YYYY-MM-DD)."""
    now = ensure_utc(now_utc or datetime.now(UTC))
    if tz_name:
        cleaned = tz_name.strip()
        if cleaned:
            try:
                return now.astimezone(ZoneInfo(cleaned)).date()
            except (ZoneInfoNotFoundError, ValueError):
                pass

    offset = clamp_tz_offset_minutes(tz_offset_minutes)
    user_tz = timezone(timedelta(minutes=offset))
    return now.astimezone(user_tz).date()


def _extract_assigned_local_date(
    user_doc: Dict[str, Any],
    tz_offset_minutes: Optional[int],
    local_today: date,
) -> date:
    raw_local = user_doc.get("cur_task_local_date")
    if isinstance(raw_local, str) and raw_local.strip():
        try:
            return date.fromisoformat(raw_local.strip())
        except ValueError:
            pass

    raw_unlock = user_doc.get("task_unlock_date")
    if raw_unlock is not None:
        try:
            utc_dt = ensure_utc(raw_unlock)
            offset = clamp_tz_offset_minutes(tz_offset_minutes)
            return (utc_dt + timedelta(minutes=offset)).date()
        except Exception:
            pass

    return local_today


def sync_user_daily_state(
    existing_user: Dict[str, Any],
    local_today: date,
    tz_offset_minutes: Optional[int] = None,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """
    Rolls the user over to a new daily task when midnight passes in their local timezone.
    Returns (updated_user_dict, mongo_set_payload).
    """
    assigned_date = _extract_assigned_local_date(existing_user, tz_offset_minutes, local_today)
    days_diff = (local_today - assigned_date).days
    update_payload: Dict[str, Any] = {}

    if days_diff <= 0:
        # Same local day (or clock shifted backward): keep today's task & status stable
        if not existing_user.get("cur_task_local_date"):
            iso_day = assigned_date.isoformat()
            existing_user["cur_task_local_date"] = iso_day
            update_payload["cur_task_local_date"] = iso_day
        return existing_user, update_payload

    # At least 1 local midnight has passed -> unlock a new daily task!
    cur_task_id = int(existing_user.get("cur_task_id", 0))
    next_task_id = (cur_task_id + 1) % len(TASK_LIST)

    was_done = existing_user.get("cur_task_status") == TaskStatus.DONE.value
    cur_streak = int(existing_user.get("cur_streak", 0))

    # Keep streak alive only if yesterday's task (days_diff == 1) was completed;
    # otherwise (task left NOT_DONE or user skipped >= 1 full calendar day) reset to 0.
    new_streak = cur_streak if (was_done and days_diff == 1) else 0
    new_unlock_dt = datetime(local_today.year, local_today.month, local_today.day, tzinfo=UTC)
    new_local_iso = local_today.isoformat()

    rolled_fields = {
        "cur_task_id": next_task_id,
        "cur_task_status": TaskStatus.NOT_DONE.value,
        "cur_streak": new_streak,
        "cur_task_local_date": new_local_iso,
        "task_unlock_date": new_unlock_dt,
    }
    existing_user.update(rolled_fields)
    update_payload.update(rolled_fields)
    return existing_user, update_payload


async def handle_user_login_and_registration(
    user_data: Dict[str, Any],
    tz_offset_minutes: Optional[int] = None,
    tz_name: Optional[str] = None,
    now_utc: Optional[datetime] = None,
) -> Dict[str, Any]:
    uid = user_data.get("uid")
    if not uid:
        logger.error("Firebase token missing UID.")
        raise ValueError("Invalid Firebase token: UID is missing.")

    local_today = resolve_user_local_date(
        tz_offset_minutes=tz_offset_minutes,
        tz_name=tz_name,
        now_utc=now_utc,
    )

    try:
        existing_user = await users_collection.find_one({"uid": uid}, {"_id": 0})

        if existing_user:
            existing_user, update_payload = sync_user_daily_state(
                existing_user,
                local_today=local_today,
                tz_offset_minutes=tz_offset_minutes,
            )
            if update_payload:
                await users_collection.update_one({"uid": uid}, {"$set": update_payload})
            return existing_user

        unlock_dt = datetime(local_today.year, local_today.month, local_today.day, tzinfo=UTC)
        new_user = {
            "uid": uid,
            "email": user_data.get("email"),
            "phone_number": user_data.get("phone_number"),
            "fish_coins": 0,
            "cur_task_id": 0,
            "cur_streak": 0,
            "max_streak": 0,
            "cur_task_local_date": local_today.isoformat(),
            "last_completed_local_date": None,
            "task_unlock_date": unlock_dt,
            "cur_task_status": TaskStatus.NOT_DONE.value,
        }

        await users_collection.insert_one(new_user)
        new_user.pop("_id", None)
        return new_user

    except Exception as exc:
        logger.exception("Error during user login logic")
        raise RuntimeError("Failed to process user login") from exc


async def delete_user_account(uid: str) -> Dict[str, Any]:
    """Delete all backend user data & submissions (and Firebase Auth record if still present)."""
    await task_submission_collection.delete_many({"uid": uid})
    await users_collection.delete_one({"uid": uid})

    try:
        from firebase_admin import auth as firebase_auth

        firebase_auth.delete_user(uid)
    except Exception as exc:
        logger.info(f"Firebase user deletion skipped/already deleted for {uid}: {exc}")

    return {"status": "deleted", "uid": uid}
