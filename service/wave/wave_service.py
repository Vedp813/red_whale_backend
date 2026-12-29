"""
Global Wave Pulse Service (v2.0):
Provides anonymous, non-toxic collective human warmth after daily quest completion:
- Total explorer wave counter for today's local date
- 3 moderated anonymous 1-sentence reflections
- 1-tap "Send a Silent Ripple 👋" appreciation counter
- 1-tap "Report" safety flag that immediately quarantines flagged content
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, date, datetime
from typing import Any, Dict, List, Optional

from fastapi import HTTPException, status

from common.helper_functions.moderation import is_safe_anonymous_reflection
from common.task_list import quest_for_local_date
from config.db.mongo_wave_collections import reflections_collection, wave_counters_collection
from service.auth.timezone_utils import resolve_verified_local_date


async def _ensure_seed_reflections(local_today: date) -> None:
    iso_date = local_today.isoformat()
    approved_count = await reflections_collection.count_documents(
        {"local_date": iso_date, "moderation_status": "approved"}
    )
    if approved_count >= 3:
        return

    quest = quest_for_local_date(local_today)
    now = datetime.now(UTC)
    for idx, text in enumerate(quest["seed_reflections"]):
        seed_id = f"seed_{iso_date.replace('-', '')}_{idx}"
        existing = await reflections_collection.find_one({"reflection_id": seed_id}, {"_id": 0})
        if existing is None:
            await reflections_collection.insert_one(
                {
                    "reflection_id": seed_id,
                    "local_date": iso_date,
                    "uid_hash": f"seed_{idx}",
                    "text": text,
                    "ripples_count": 12 + (idx * 5),
                    "reports_count": 0,
                    "moderation_status": "approved",
                    "created_at": now,
                }
            )


async def record_wave_completion_and_reflection(
    uid: str,
    local_today: date,
    reflection_note: str,
    share_anonymously: bool = True,
    now_utc: Optional[datetime] = None,
) -> None:
    iso_date = local_today.isoformat()
    now = now_utc or datetime.now(UTC)

    await wave_counters_collection.update_one(
        {"local_date": iso_date},
        {"$inc": {"completed_count": 1}},
        upsert=True,
    )

    if not share_anonymously or not reflection_note:
        return

    is_safe, normalized = is_safe_anonymous_reflection(reflection_note)
    if not is_safe:
        return

    uid_hash = hashlib.sha256(f"wave:{uid}".encode("utf-8")).hexdigest()[:16]
    await reflections_collection.insert_one(
        {
            "reflection_id": uuid.uuid4().hex[:16],
            "local_date": iso_date,
            "uid_hash": uid_hash,
            "text": normalized,
            "ripples_count": 1,
            "reports_count": 0,
            "moderation_status": "approved",
            "created_at": now,
        }
    )


async def get_global_wave_pulse(
    tz_name: Optional[str] = None,
    tz_offset_minutes: Optional[int] = None,
    local_date_override: Optional[date] = None,
) -> Dict[str, Any]:
    if local_date_override is not None:
        local_today = local_date_override
    else:
        local_today, _ = resolve_verified_local_date(
            tz_name=tz_name,
            tz_offset_minutes=tz_offset_minutes,
        )

    await _ensure_seed_reflections(local_today)
    iso_date = local_today.isoformat()

    counter_doc = await wave_counters_collection.find_one({"local_date": iso_date}, {"_id": 0})
    real_completions = int((counter_doc or {}).get("completed_count", 0))

    docs: List[Dict[str, Any]] = await (
        reflections_collection.find(
            {"local_date": iso_date, "moderation_status": "approved"},
            {"_id": 0},
        )
        .sort("ripples_count", -1)
        .limit(3)
        .to_list(length=3)
    )

    reflections = [
        {
            "reflection_id": d["reflection_id"],
            "text": d["text"],
            "ripples_count": int(d.get("ripples_count", 0)),
        }
        for d in docs
    ]

    return {
        "quest_date": iso_date,
        "completed_count": max(real_completions, len(reflections)),
        "reflections": reflections,
    }


async def send_silent_ripple(reflection_id: str) -> Dict[str, Any]:
    doc = await reflections_collection.find_one(
        {"reflection_id": reflection_id, "moderation_status": "approved"},
        {"_id": 0},
    )
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Reflection not found.")

    new_count = int(doc.get("ripples_count", 0)) + 1
    await reflections_collection.update_one(
        {"reflection_id": reflection_id},
        {"$set": {"ripples_count": new_count}},
    )
    return {
        "reflection_id": reflection_id,
        "ripples_count": new_count,
    }


async def report_reflection(reflection_id: str, reason: str = "inappropriate") -> Dict[str, Any]:
    doc = await reflections_collection.find_one({"reflection_id": reflection_id}, {"_id": 0})
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Reflection not found.")

    await reflections_collection.update_one(
        {"reflection_id": reflection_id},
        {
            "$inc": {"reports_count": 1},
            "$set": {
                "moderation_status": "quarantined",
                "last_report_reason": (reason or "inappropriate")[:80],
            },
        },
    )
    return {
        "status": "quarantined",
        "reflection_id": reflection_id,
    }
