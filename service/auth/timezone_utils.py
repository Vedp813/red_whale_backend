"""
Anti-cheat IANA Timezone validation, 14h UTC farming cooldown, 36h Travel Grace Window,
and compassionate Streak Buoy Shield rescue engine.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta, timezone, tzinfo
from typing import Dict, Optional, Tuple
from zoneinfo import ZoneInfo, available_timezones

from fastapi import HTTPException, status

VALID_ZONES = available_timezones()

# Permitted OS short abbreviations mapped to their valid UTC offset(s) in minutes
_LEGACY_ABBREV_OFFSETS: Dict[str, Tuple[int, ...]] = {
    "UTC": (0,),
    "GMT": (0,),
    "PST": (-480,),
    "PDT": (-420,),
    "MST": (-420,),
    "MDT": (-360,),
    "CST": (-360, 480, -300),
    "CDT": (-300, -240),
    "EST": (-300,),
    "EDT": (-240,),
    "IST": (330, 120, 60),
    "JST": (540,),
    "CET": (60,),
    "CEST": (120,),
    "BST": (60,),
    "SGT": (480,),
    "AEST": (600,),
    "AEDT": (660,),
    "ACST": (570,),
    "ACDT": (630,),
    "NST": (-210,),
    "NDT": (-150,),
    "IRST": (210,),
    "IRDT": (270,),
    "AFT": (270,),
    "MMT": (390,),
    "ACWST": (525,),
    "CHAST": (765,),
    "CHADT": (825,),
    "MART": (-570,),
}

MIN_UTC_GAP_BETWEEN_STREAK_AWARDS = timedelta(hours=14)
MAX_UTC_TRAVEL_GRACE_WINDOW = timedelta(hours=36)


def ensure_utc(dt: datetime | str) -> datetime:
    """Normalize naive datetimes (as returned by MongoDB) or ISO strings to UTC."""
    if isinstance(dt, str):
        parsed = datetime.fromisoformat(dt.replace("Z", "+00:00"))
        return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def validate_offset_bounds(tz_offset_minutes: Optional[int]) -> Optional[int]:
    if tz_offset_minutes is None:
        return None
    val = int(tz_offset_minutes)
    if not (-720 <= val <= 840):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid timezone offset. Must be between -720 and +840 minutes.",
        )
    return val


def resolve_verified_timezone_info(
    tz_name: Optional[str] = None,
    tz_offset_minutes: Optional[int] = None,
    now_utc: Optional[datetime] = None,
) -> Tuple[date, str, tzinfo]:
    """
    Validates X-Timezone-Name against Python's IANA database (or verified legacy abbreviation map)
    and cross-checks X-Timezone-Offset-Minutes within 60 minutes to block spoofed timezone headers.
    Returns (verified_local_date, canonical_tz_label, tz_object).
    """
    utc_now = ensure_utc(now_utc or datetime.now(UTC))
    verified_offset = validate_offset_bounds(tz_offset_minutes)
    cleaned_name = (tz_name or "").strip()

    if cleaned_name and cleaned_name in VALID_ZONES:
        tz = ZoneInfo(cleaned_name)
        local_now = utc_now.astimezone(tz)
        if verified_offset is not None:
            utcoffset = local_now.utcoffset()
            expected_minutes = int((utcoffset.total_seconds() if utcoffset else 0) // 60)
            if abs(expected_minutes - verified_offset) > 60:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Timezone header mismatch between IANA zone and UTC offset.",
                )
        return local_now.date(), cleaned_name, tz

    if cleaned_name:
        upper = cleaned_name.upper()
        allowed_offsets = _LEGACY_ABBREV_OFFSETS.get(upper)
        if allowed_offsets is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid IANA timezone name.",
            )
        if verified_offset is not None:
            if not any(abs(exp - verified_offset) <= 60 for exp in allowed_offsets):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Timezone header mismatch between timezone abbreviation and UTC offset.",
                )
            fixed_tz = timezone(timedelta(minutes=verified_offset))
            return utc_now.astimezone(fixed_tz).date(), f"UTC{verified_offset:+d}m", fixed_tz
        default_off = allowed_offsets[0]
        fixed_tz = timezone(timedelta(minutes=default_off))
        return utc_now.astimezone(fixed_tz).date(), upper, fixed_tz

    if verified_offset is not None:
        fixed_tz = timezone(timedelta(minutes=verified_offset))
        return utc_now.astimezone(fixed_tz).date(), f"UTC{verified_offset:+d}m", fixed_tz

    return utc_now.date(), "UTC", UTC


def resolve_verified_local_date(
    tz_name: Optional[str] = None,
    tz_offset_minutes: Optional[int] = None,
    now_utc: Optional[datetime] = None,
) -> Tuple[date, str]:
    local_day, label, _ = resolve_verified_timezone_info(
        tz_name=tz_name,
        tz_offset_minutes=tz_offset_minutes,
        now_utc=now_utc,
    )
    return local_day, label


def evaluate_streak_transition(
    prev_local_date: Optional[date],
    prev_submitted_utc: Optional[datetime],
    new_local_date: date,
    now_utc: datetime,
    current_streak: int,
    buoy_shields: int,
) -> Tuple[int, int, bool]:
    """
    Evaluates a new daily quest completion and returns (new_streak, remaining_shields, used_shield).
    - Permanently rejects back-dated calendar submissions (`day_delta <= 0`) with 400 Bad Request.
    - Blocks rapid timezone-flip Fish Coin farming (< 14h real UTC elapsed between distinct dates).
    - Grants a 36h real UTC Travel Grace Window when crossing the International Date Line.
    - Automatically consumes 1 Streak Buoy Shield when 1 calendar day was missed (> 36h).
    """
    safe_now = ensure_utc(now_utc)
    safe_prev_utc = ensure_utc(prev_submitted_utc) if prev_submitted_utc is not None else None

    if prev_local_date is None:
        return 1, buoy_shields, False

    if new_local_date == prev_local_date:
        return max(1, current_streak), buoy_shields, False

    day_delta = (new_local_date - prev_local_date).days
    if day_delta <= 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot submit a quest for an earlier calendar date than your last completed wave.",
        )

    if safe_prev_utc is not None and (safe_now - safe_prev_utc) < MIN_UTC_GAP_BETWEEN_STREAK_AWARDS:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Daily wave cooldown active. Please wait until your next real local day.",
        )

    if day_delta == 1:
        return current_streak + 1, buoy_shields, False

    if day_delta == 2 and safe_prev_utc is not None and (safe_now - safe_prev_utc) <= MAX_UTC_TRAVEL_GRACE_WINDOW:
        return current_streak + 1, buoy_shields, False

    if day_delta == 2 and buoy_shields > 0:
        return current_streak + 1, buoy_shields - 1, True

    return 1, buoy_shields, False
