"""
Authentication endpoints (v2.0):
- POST /api/v1/auth/login          — verify Bearer token (Firebase or Email JWT), sync local-time wave, optional Guest merge
- POST /api/v1/auth/email/register — register Email/Password account + optional Guest streak/coin merge
- POST /api/v1/auth/email/login    — sign in with Email/Password + optional Guest streak/coin merge
- DELETE /api/v1/auth/account      — permanently delete account, submissions, and all stored media
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, Body, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field

from common.helper_functions.rate_limiter import rate_limiter
from service.auth.auth import verify_auth_token
from service.auth.login import (
    delete_user_account,
    handle_user_login_and_registration,
    login_email_account,
    register_email_account,
)

router = APIRouter()


class GuestMergePayload(BaseModel):
    quest_date: Optional[str] = Field(default=None, max_length=16)
    reflection_note: Optional[str] = Field(default="", max_length=500)
    used_gentle_swap: bool = False
    gentle_reason: Optional[str] = Field(default=None, max_length=64)
    idempotency_key: Optional[str] = Field(default=None, max_length=128)


class LoginRequestBody(BaseModel):
    guest_merge: Optional[GuestMergePayload] = None


class EmailRegisterRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=254)
    password: str = Field(..., min_length=8, max_length=128)
    display_name: Optional[str] = Field(default=None, max_length=60)
    guest_merge: Optional[GuestMergePayload] = None


class EmailLoginRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=254)
    password: str = Field(..., min_length=1, max_length=128)
    guest_merge: Optional[GuestMergePayload] = None


@router.post("/login", response_model=Dict[str, Any])
async def login(
    payload: Optional[LoginRequestBody] = Body(default=None),
    user_data: Dict[str, Any] = Depends(verify_auth_token),
    tz_offset_minutes: Optional[int] = Header(default=None, alias="X-Timezone-Offset-Minutes"),
    tz_name: Optional[str] = Header(default=None, alias="X-Timezone-Name"),
) -> Dict[str, Any]:
    try:
        await rate_limiter(
            uid=user_data["uid"],
            func_name="login",
            max_requests=100,
            time_window=60,
        )
        guest_dict = payload.guest_merge.model_dump() if (payload and payload.guest_merge) else None
        return await handle_user_login_and_registration(
            user_data,
            tz_offset_minutes=tz_offset_minutes,
            tz_name=tz_name,
            guest_merge=guest_dict,
        )
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=500, detail="Internal Server Error")


@router.post("/email/register", response_model=Dict[str, Any])
async def email_register(
    payload: EmailRegisterRequest,
    request: Request,
    tz_offset_minutes: Optional[int] = Header(default=None, alias="X-Timezone-Offset-Minutes"),
    tz_name: Optional[str] = Header(default=None, alias="X-Timezone-Name"),
) -> Dict[str, Any]:
    client_ip = request.client.host if request.client else "anon"
    await rate_limiter(uid=f"ip:{client_ip}", func_name="email_register", max_requests=15, time_window=60)
    guest_dict = payload.guest_merge.model_dump() if payload.guest_merge else None
    return await register_email_account(
        email=payload.email,
        password=payload.password,
        display_name=payload.display_name,
        tz_offset_minutes=tz_offset_minutes,
        tz_name=tz_name,
        guest_merge=guest_dict,
    )


@router.post("/email/login", response_model=Dict[str, Any])
async def email_login(
    payload: EmailLoginRequest,
    request: Request,
    tz_offset_minutes: Optional[int] = Header(default=None, alias="X-Timezone-Offset-Minutes"),
    tz_name: Optional[str] = Header(default=None, alias="X-Timezone-Name"),
) -> Dict[str, Any]:
    client_ip = request.client.host if request.client else "anon"
    await rate_limiter(uid=f"ip:{client_ip}", func_name="email_login", max_requests=25, time_window=60)
    guest_dict = payload.guest_merge.model_dump() if payload.guest_merge else None
    return await login_email_account(
        email=payload.email,
        password=payload.password,
        tz_offset_minutes=tz_offset_minutes,
        tz_name=tz_name,
        guest_merge=guest_dict,
    )


@router.delete("/account", response_model=Dict[str, Any])
async def delete_account(
    user_data: Dict[str, Any] = Depends(verify_auth_token),
) -> Dict[str, Any]:
    try:
        await rate_limiter(
            uid=user_data["uid"],
            func_name="delete_account",
            max_requests=10,
            time_window=60,
        )
        return await delete_user_account(user_data["uid"])
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=500, detail="Failed to delete account")
