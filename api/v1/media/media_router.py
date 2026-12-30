"""
Pre-Signed Direct Media Upload Router (`/api/v1/media`):
- POST /api/v1/media/upload-url           — issues a 5-minute pre-signed PUT URL (`<= 5 MB`, `image/webp|jpeg|png`)
- PUT  /api/v1/media/direct/{media_key}   — HMAC-signed direct PUT endpoint with streaming size cap & EXIF stripping
"""

from __future__ import annotations

from typing import Any, Dict, Literal

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, Field

from common.helper_functions.image_sanitizer import MAX_UPLOAD_BYTES
from common.helper_functions.rate_limiter import rate_limiter
from service.auth.auth import verify_auth_token
from service.media.media_service import (
    create_presigned_upload_slot,
    receive_direct_put_upload,
    serve_signed_inline_media,
)

router = APIRouter()


class MediaUploadUrlRequest(BaseModel):
    content_type: Literal["image/webp", "image/jpeg", "image/png"] = "image/webp"
    content_length: int = Field(..., gt=0, le=MAX_UPLOAD_BYTES)


class MediaUploadUrlResponse(BaseModel):
    media_key: str
    upload_url: str
    method: str
    expires_in_seconds: int
    required_headers: Dict[str, str]


@router.post("/upload-url", response_model=MediaUploadUrlResponse)
async def issue_media_upload_url(
    payload: MediaUploadUrlRequest,
    request: Request,
    user_data: Dict[str, Any] = Depends(verify_auth_token),
) -> Dict[str, Any]:
    await rate_limiter(
        uid=user_data["uid"],
        func_name="issue_media_upload_url",
        max_requests=20,
        time_window=60,
    )
    forwarded_proto = request.headers.get("x-forwarded-proto")
    scheme = forwarded_proto.split(",")[0].strip() if forwarded_proto else request.url.scheme
    host = request.headers.get("host") or request.url.netloc
    base_url = f"{scheme}://{host}"

    return await create_presigned_upload_slot(
        uid=user_data["uid"],
        content_type=payload.content_type,
        content_length=payload.content_length,
        base_url=base_url,
    )


@router.put("/direct/{media_key:path}", response_model=Dict[str, Any])
async def direct_put_media(
    media_key: str,
    request: Request,
    exp: int = Query(...),
    ct: str = Query(...),
    max_bytes: int = Query(...),
    sig: str = Query(...),
) -> Dict[str, Any]:
    return await receive_direct_put_upload(
        request=request,
        media_key=media_key,
        exp=exp,
        ct=ct,
        max_bytes=max_bytes,
        sig=sig,
    )


@router.get("/view/{media_key:path}")
async def view_signed_media(
    media_key: str,
    exp: int = Query(...),
    sig: str = Query(...),
) -> Response:
    raw_bytes, mime = await serve_signed_inline_media(media_key=media_key, exp=exp, sig=sig)
    return Response(
        content=raw_bytes,
        media_type=mime,
        headers={"Cache-Control": "private, max-age=900"},
    )
