"""
Task submission & cursor-paginated submission history endpoints (v2.0):
- POST /api/v1/submit/task    — lightweight typed JSON submission referencing pre-signed `media_key` + `idempotency_key`
- GET  /api/v1/submit/history — today's active quest pair + cursor-paginated completed wave history
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, Field

from common.helper_functions.rate_limiter import rate_limiter
from service.auth.auth import verify_auth_token
from service.submit_task.submit import get_user_task_history, submit_task_service

router = APIRouter()


class SubmitTaskRequest(BaseModel):
    idempotency_key: str = Field(..., min_length=6, max_length=128)
    quest_date: Optional[str] = Field(default=None, max_length=16)
    used_gentle_swap: bool = False
    gentle_reason: Optional[str] = Field(default=None, max_length=64)
    media_key: Optional[str] = Field(default=None, max_length=256)
    reflection_note: str = Field(default="", max_length=1000)
    share_anonymously: bool = True


class SubmissionHistoryItem(BaseModel):
    task_id: int
    task: str
    details: str
    used_gentle_swap: bool = False
    has_image: bool
    image_url: Optional[str] = None
    local_date: Optional[str] = None
    created_at: Optional[datetime] = None


class SubmissionHistoryResponse(BaseModel):
    cur_task_id: int
    cur_task: str
    cur_gentle_task: str
    cur_task_status: str
    cur_task_local_date: str
    total_completed: int = 0
    submissions: List[SubmissionHistoryItem]
    next_cursor: Optional[str] = None
    has_more: bool = False


@router.post("/task", response_model=Dict[str, Any])
async def submit_task(
    payload: SubmitTaskRequest,
    user_data: Dict[str, Any] = Depends(verify_auth_token),
    tz_offset_minutes: Optional[int] = Header(default=None, alias="X-Timezone-Offset-Minutes"),
    tz_name: Optional[str] = Header(default=None, alias="X-Timezone-Name"),
) -> Dict[str, Any]:
    try:
        await rate_limiter(
            uid=user_data["uid"],
            func_name="submit_task",
            max_requests=20,
            time_window=60,
        )
        return await submit_task_service(
            user_data=user_data,
            msg=payload.reflection_note,
            media_key=payload.media_key,
            idempotency_key=payload.idempotency_key,
            quest_date=payload.quest_date,
            used_gentle_swap=payload.used_gentle_swap,
            gentle_reason=payload.gentle_reason,
            share_anonymously=payload.share_anonymously,
            tz_offset_minutes=tz_offset_minutes,
            tz_name=tz_name,
        )
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=500, detail="Internal Server Error")


@router.get("/history", response_model=SubmissionHistoryResponse)
async def get_history(
    cursor: Optional[str] = Query(default=None, max_length=16, description="ISO date cursor (YYYY-MM-DD)"),
    limit: int = Query(default=20, ge=1, le=50),
    user_data: Dict[str, Any] = Depends(verify_auth_token),
    tz_offset_minutes: Optional[int] = Header(default=None, alias="X-Timezone-Offset-Minutes"),
    tz_name: Optional[str] = Header(default=None, alias="X-Timezone-Name"),
) -> Dict[str, Any]:
    try:
        await rate_limiter(
            uid=user_data["uid"],
            func_name="get_history",
            max_requests=60,
            time_window=60,
        )
        return await get_user_task_history(
            user_data=user_data,
            tz_offset_minutes=tz_offset_minutes,
            tz_name=tz_name,
            cursor=cursor,
            limit=limit,
        )
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=500, detail="Internal Server Error")
