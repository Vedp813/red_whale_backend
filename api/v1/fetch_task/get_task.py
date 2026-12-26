"""
This API returns a task description for a given task ID.
"""
import inspect
from typing import Dict, Any
from fastapi import APIRouter, Depends, HTTPException

from common.helper_functions.rate_limiter import rate_limiter
from service.auth.auth import verify_firebase_token
from service.fetch_task.get_task import get_task_by_id

router = APIRouter()


@router.get("/{task_id}", response_model=Dict[str, Any])
async def get_task(
        task_id: int,
        user_data: Dict[str, Any] = Depends(verify_firebase_token)
) -> Dict[str, Any]:
    try:
        await rate_limiter(
            uid=user_data["uid"],
            func_name=inspect.currentframe().f_code.co_name,
            max_requests=100,
            time_window=60
        )

        return await get_task_by_id(task_id)

    except HTTPException as http_exc:
        raise http_exc
    except Exception:
        raise HTTPException(status_code=500, detail="Internal Server Error")
