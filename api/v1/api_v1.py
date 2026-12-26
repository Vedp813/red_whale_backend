from fastapi import APIRouter


from api.v1.auth.login import router as auth_router
from api.v1.fetch_task.get_task import router as fetch_task_router
from api.v1.submit_task.submit import router as submit_task_router


api_router = APIRouter()

api_router.include_router(auth_router, prefix="/auth", tags=["Auth"])
api_router.include_router(fetch_task_router, prefix="/task", tags=["Task"])
api_router.include_router(submit_task_router, prefix="/submit", tags=["Task"])