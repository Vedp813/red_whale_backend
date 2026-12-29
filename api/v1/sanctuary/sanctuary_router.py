"""
Fish Coin Ocean Sanctuary Router (`/api/v1/sanctuary`):
- GET  /api/v1/sanctuary/catalog — returns catalog + user's coins, Streak Buoy Shields, unlocked themes & companions
- POST /api/v1/sanctuary/unlock  — unlocks Streak Buoy Shield (5), Ocean Theme (10–25), or Reef Companion (15)
- POST /api/v1/sanctuary/equip   — equips an unlocked Ocean Theme or Reef Companion
"""

from __future__ import annotations

from typing import Any, Dict, Literal, Optional

from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel, Field

from common.helper_functions.rate_limiter import rate_limiter
from service.auth.auth import verify_auth_token
from service.sanctuary.sanctuary_service import (
    equip_sanctuary_item,
    get_sanctuary_state,
    unlock_sanctuary_item,
)

router = APIRouter()


class SanctuaryUnlockRequest(BaseModel):
    item_type: Literal["buoy_shield", "theme", "companion"]
    item_id: str = Field(..., min_length=2, max_length=64)


class SanctuaryEquipRequest(BaseModel):
    item_type: Literal["theme", "companion"]
    item_id: Optional[str] = Field(default=None, max_length=64)


@router.get("/catalog", response_model=Dict[str, Any])
async def sanctuary_catalog(
    user_data: Dict[str, Any] = Depends(verify_auth_token),
    tz_offset_minutes: Optional[int] = Header(default=None, alias="X-Timezone-Offset-Minutes"),
    tz_name: Optional[str] = Header(default=None, alias="X-Timezone-Name"),
) -> Dict[str, Any]:
    await rate_limiter(uid=user_data["uid"], func_name="sanctuary_catalog", max_requests=60, time_window=60)
    return await get_sanctuary_state(
        user_data,
        tz_offset_minutes=tz_offset_minutes,
        tz_name=tz_name,
    )


@router.post("/unlock", response_model=Dict[str, Any])
async def sanctuary_unlock(
    payload: SanctuaryUnlockRequest,
    user_data: Dict[str, Any] = Depends(verify_auth_token),
    tz_offset_minutes: Optional[int] = Header(default=None, alias="X-Timezone-Offset-Minutes"),
    tz_name: Optional[str] = Header(default=None, alias="X-Timezone-Name"),
) -> Dict[str, Any]:
    await rate_limiter(uid=user_data["uid"], func_name="sanctuary_unlock", max_requests=30, time_window=60)
    return await unlock_sanctuary_item(
        user_data,
        item_type=payload.item_type,
        item_id=payload.item_id,
        tz_offset_minutes=tz_offset_minutes,
        tz_name=tz_name,
    )


@router.post("/equip", response_model=Dict[str, Any])
async def sanctuary_equip(
    payload: SanctuaryEquipRequest,
    user_data: Dict[str, Any] = Depends(verify_auth_token),
    tz_offset_minutes: Optional[int] = Header(default=None, alias="X-Timezone-Offset-Minutes"),
    tz_name: Optional[str] = Header(default=None, alias="X-Timezone-Name"),
) -> Dict[str, Any]:
    await rate_limiter(uid=user_data["uid"], func_name="sanctuary_equip", max_requests=40, time_window=60)
    return await equip_sanctuary_item(
        user_data,
        item_type=payload.item_type,
        item_id=payload.item_id,
        tz_offset_minutes=tz_offset_minutes,
        tz_name=tz_name,
    )
