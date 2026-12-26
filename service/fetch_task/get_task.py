from fastapi import HTTPException
from typing import Dict, Any

from common.task_list import TASK_LIST


async def get_task_by_id(task_id: int) -> Dict[str, Any]:
    if task_id not in TASK_LIST:
        raise HTTPException(status_code=404, detail="Task not found")

    return {
        "task_id": task_id,
        "task": TASK_LIST[task_id]
    }
