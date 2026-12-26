"""
Task submission & submission history endpoints:
- POST /api/v1/submit/task    — submit today's daily task with optional note and optional photo
- GET  /api/v1/submit/history — fetch today's task status + completed task history in a single call
"""

import io
from email.parser import BytesParser
from email.policy import default as default_email_policy
from typing import Any, Dict, Optional, Tuple

from fastapi import APIRouter, Depends, Header, HTTPException, Request, UploadFile
from starlette.datastructures import Headers

from common.helper_functions.rate_limiter import rate_limiter
from service.auth.auth import verify_firebase_token
from service.submit_task.submit import get_user_task_history, submit_task_service

router = APIRouter()


async def _extract_msg_and_image(request: Request) -> Tuple[str, Optional[UploadFile]]:
    """
    Parses multipart/form-data using Starlette's native form parser (python-multipart on Render),
    with a stdlib RFC-2046 fallback for lightweight local virtual environments.
    """
    try:
        form = await request.form()
        raw_msg = form.get("msg")
        msg = str(raw_msg) if raw_msg is not None else ""
        raw_img = form.get("image")
        image = raw_img if isinstance(raw_img, UploadFile) else None
        return msg, image
    except AssertionError:
        # python-multipart not installed in local dev venv -> parse multipart via Python stdlib
        content_type = request.headers.get("content-type", "")
        raw_body = await request.body()
        if "multipart/form-data" not in content_type.lower():
            return "", None

        mime_bytes = (
            f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode("utf-8")
            + raw_body
        )
        parsed = BytesParser(policy=default_email_policy).parsebytes(mime_bytes)
        msg = ""
        image: Optional[UploadFile] = None

        for part in parsed.iter_parts():
            if part.get_content_disposition() != "form-data":
                continue
            field_name = part.get_param("name", header="content-disposition")
            filename = part.get_filename()
            payload = part.get_payload(decode=True) or b""
            if field_name == "msg" and not filename:
                msg = payload.decode("utf-8", errors="replace")
            elif field_name == "image" and filename:
                part_ct = part.get_content_type() or "image/jpeg"
                image = UploadFile(
                    file=io.BytesIO(payload),
                    size=len(payload),
                    filename=filename,
                    headers=Headers({"content-type": part_ct}),
                )
        return msg, image


@router.post("/task", response_model=Dict[str, Any])
async def submit_task(
    request: Request,
    user_data: Dict[str, Any] = Depends(verify_firebase_token),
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
        msg, image = await _extract_msg_and_image(request)
        return await submit_task_service(
            user_data=user_data,
            msg=msg,
            image=image,
            tz_offset_minutes=tz_offset_minutes,
            tz_name=tz_name,
        )
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=500, detail="Internal Server Error")


@router.get("/history", response_model=Dict[str, Any])
async def get_history(
    user_data: Dict[str, Any] = Depends(verify_firebase_token),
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
        )
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=500, detail="Internal Server Error")
