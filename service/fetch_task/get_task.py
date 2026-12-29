"""
Edge- & Redis-cacheable Daily Quest resolver for 1,000,000+ midnight unlocks.
Eliminates sequential integer task_id enumeration (IDOR) so future quests can NEVER be scraped ahead of midnight.
"""

from __future__ import annotations

import json
import time
from datetime import date, datetime
from typing import Any, Dict, Optional, Tuple

from common.task_list import quest_for_local_date
from config.db.mongo_wave_collections import wave_counters_collection
from config.redis.redis_client import redis_client
from service.auth.timezone_utils import resolve_verified_local_date

# Process-local L1 cache: iso_date -> (payload_dict, expires_monotonic)
_L1_QUEST_CACHE: Dict[str, Tuple[Dict[str, Any], float]] = {}
_L1_TTL_SECONDS = 60.0
_REDIS_TTL_SECONDS = 900


async def get_today_quest_for_timezone(
    tz_name: Optional[str] = None,
    tz_offset_minutes: Optional[int] = None,
    now_utc: Optional[datetime] = None,
) -> Dict[str, Any]:
    local_today, canonical_tz = resolve_verified_local_date(
        tz_name=tz_name,
        tz_offset_minutes=tz_offset_minutes,
        now_utc=now_utc,
    )
    return await get_quest_for_verified_date(local_today, canonical_tz=canonical_tz)


async def get_quest_for_verified_date(
    local_today: date,
    canonical_tz: str = "UTC",
) -> Dict[str, Any]:
    iso_date = local_today.isoformat()
    now_mono = time.monotonic()

    cached = _L1_QUEST_CACHE.get(iso_date)
    if cached is not None and cached[1] > now_mono:
        result = dict(cached[0])
        result["timezone"] = canonical_tz
        return result

    redis_key = f"daily_quest:v2:{iso_date}"
    if redis_client is not None:
        try:
            raw = await redis_client.get(redis_key)
            if raw:
                parsed = json.loads(raw)
                _L1_QUEST_CACHE[iso_date] = (parsed, now_mono + _L1_TTL_SECONDS)
                result = dict(parsed)
                result["timezone"] = canonical_tz
                return result
        except Exception:
            pass

    quest_entry = quest_for_local_date(local_today)
    counter_doc = await wave_counters_collection.find_one({"local_date": iso_date}, {"_id": 0})
    live_count = int((counter_doc or {}).get("completed_count", 0))

    payload = {
        "quest_date": iso_date,
        "task_id": int(quest_entry["task_id"]),
        "task": quest_entry["task"],
        "gentle_task": quest_entry["gentle_task"],
        "global_wave_count": max(live_count, len(quest_entry["seed_reflections"])),
    }

    _L1_QUEST_CACHE[iso_date] = (payload, now_mono + _L1_TTL_SECONDS)
    if redis_client is not None:
        try:
            await redis_client.setex(redis_key, _REDIS_TTL_SECONDS, json.dumps(payload))
        except Exception:
            pass

    result = dict(payload)
    result["timezone"] = canonical_tz
    return result
