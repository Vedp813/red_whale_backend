"""
Authentication endpoints:
- POST /api/v1/auth/login   — verify Firebase ID token, apply local-time daily task rollover, return user profile
- DELETE /api/v1/auth/account — permanently delete user account & task submissions (Google Play / App Store requirement)
"""

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Header, HTTPException

from common.helper_functions.rate_limiter import rate_limiter
from service.auth.auth import verify_firebase_token
from service.auth.login import delete_user_account, handle_user_login_and_registration

router = APIRouter()


@router.post("/login", response_model=Dict[str, Any])
async def login(
    user_data: Dict[str, Any] = Depends(verify_firebase_token),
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
        return await handle_user_login_and_registration(
            user_data,
            tz_offset_minutes=tz_offset_minutes,
            tz_name=tz_name,
        )
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=500, detail="Internal Server Error")


@router.delete("/account", response_model=Dict[str, Any])
async def delete_account(
    user_data: Dict[str, Any] = Depends(verify_firebase_token),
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
