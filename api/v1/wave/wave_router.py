"""
Global Wave Pulse Router (`/api/v1/wave`):
- GET  /api/v1/wave/pulse                    — today's collective wave count + 3 moderated anonymous reflections
- POST /api/v1/wave/ripple/{reflection_id}   — 1-tap "Send a Silent Ripple 👋" appreciation counter
- POST /api/v1/wave/report/{reflection_id}   — 1-tap safety report & quarantine
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Body, Depends, Header, Request
from pydantic import BaseModel, Field

from common.helper_functions.rate_limiter import rate_limiter
from service.auth.auth import optional_auth_token
from service.wave.wave_service import (
    get_global_wave_pulse,
    report_reflection,
    send_silent_ripple,
)

router = APIRouter()


class ReflectionItem(BaseModel):
    reflection_id: str
    text: str
    ripples_count: int


class GlobalWavePulseResponse(BaseModel):
    quest_date: str
    completed_count: int
    reflections: List[ReflectionItem]


class ReportReflectionRequest(BaseModel):
    reason: str = Field(default="inappropriate", max_length=80)


def _resolve_actor_key(request: Request, user_data: Optional[Dict[str, Any]]) -> str:
    if user_data and user_data.get("uid"):
        return f"uid:{user_data['uid']}"
    return f"ip:{request.client.host if request.client else 'anon'}"


@router.get("/pulse", response_model=GlobalWavePulseResponse)
async def fetch_wave_pulse(
    request: Request,
    user_data: Optional[Dict[str, Any]] = Depends(optional_auth_token),
    tz_offset_minutes: Optional[int] = Header(default=None, alias="X-Timezone-Offset-Minutes"),
    tz_name: Optional[str] = Header(default=None, alias="X-Timezone-Name"),
) -> Dict[str, Any]:
    actor_key = _resolve_actor_key(request, user_data)
    await rate_limiter(uid=actor_key, func_name="fetch_wave_pulse", max_requests=90, time_window=60)
    viewer_uid = str(user_data["uid"]) if user_data and user_data.get("uid") else None
    return await get_global_wave_pulse(
        tz_name=tz_name,
        tz_offset_minutes=tz_offset_minutes,
        viewer_uid=viewer_uid,
    )


@router.post("/ripple/{reflection_id}", response_model=Dict[str, Any])
async def ripple_reflection(
    reflection_id: str,
    request: Request,
    user_data: Optional[Dict[str, Any]] = Depends(optional_auth_token),
) -> Dict[str, Any]:
    actor_key = _resolve_actor_key(request, user_data)
    await rate_limiter(uid=actor_key, func_name="ripple_reflection", max_requests=30, time_window=60)
    return await send_silent_ripple(reflection_id, actor_key=actor_key)


@router.post("/report/{reflection_id}", response_model=Dict[str, Any])
async def flag_reflection(
    reflection_id: str,
    request: Request,
    payload: Optional[ReportReflectionRequest] = Body(default=None),
    user_data: Optional[Dict[str, Any]] = Depends(optional_auth_token),
) -> Dict[str, Any]:
    actor_key = _resolve_actor_key(request, user_data)
    await rate_limiter(uid=actor_key, func_name="flag_reflection", max_requests=20, time_window=60)
    reason = payload.reason if payload else "inappropriate"
    return await report_reflection(
        reflection_id,
        reason=reason,
        is_authenticated=bool(user_data and user_data.get("uid")),
        actor_key=actor_key,
    )
