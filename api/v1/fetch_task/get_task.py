"""
Daily Quest Fetch Endpoint (v2.0):
- GET /api/v1/task/today — Edge- & Redis-cached daily quest pair (`task` + `gentle_task`) unlocked on local midnight.
- Sequential integer `/api/v1/task/{task_id}` enumeration has been intentionally removed to prevent IDOR scraping of future quests.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from pydantic import BaseModel

from common.helper_functions.rate_limiter import rate_limiter
from service.auth.auth import optional_auth_token
from service.fetch_task.get_task import get_today_quest_for_timezone

router = APIRouter()


class TodayQuestResponse(BaseModel):
    quest_date: str
    task_id: int
    task: str
    gentle_task: str
    global_wave_count: int
    timezone: str


@router.get("/today", response_model=TodayQuestResponse)
async def get_today_task(
    request: Request,
    response: Response,
    tz: Optional[str] = Query(default=None, description="Validated IANA timezone name (e.g., Asia/Kolkata)"),
    user_data: Optional[Dict[str, Any]] = Depends(optional_auth_token),
    tz_offset_minutes: Optional[int] = Header(default=None, alias="X-Timezone-Offset-Minutes"),
    tz_name: Optional[str] = Header(default=None, alias="X-Timezone-Name"),
) -> Dict[str, Any]:
    limiter_key = user_data["uid"] if user_data else f"ip:{request.client.host if request.client else 'anon'}"
    await rate_limiter(
        uid=limiter_key,
        func_name="get_today_task",
        max_requests=180,
        time_window=60,
    )

    effective_tz = tz or tz_name
    payload = await get_today_quest_for_timezone(
        tz_name=effective_tz,
        tz_offset_minutes=tz_offset_minutes,
    )

    # Allow Cloudflare CDN / Edge KV caching for unauthenticated/Guest midnight wave unlocks
    if user_data is None:
        response.headers["Cache-Control"] = "public, max-age=300, s-maxage=900"
        response.headers["Vary"] = "X-Timezone-Name, X-Timezone-Offset-Minutes"
    else:
        response.headers["Cache-Control"] = "private, max-age=120"

    return payload
