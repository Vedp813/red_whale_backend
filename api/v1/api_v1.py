from __future__ import annotations

from fastapi import APIRouter

from api.v1.auth.login import router as auth_router
from api.v1.fetch_task.get_task import router as fetch_task_router
from api.v1.media.media_router import router as media_router
from api.v1.sanctuary.sanctuary_router import router as sanctuary_router
from api.v1.submit_task.submit import router as submit_task_router
from api.v1.wave.wave_router import router as wave_router

api_router = APIRouter()

api_router.include_router(auth_router, prefix="/auth", tags=["Auth"])
api_router.include_router(fetch_task_router, prefix="/task", tags=["Task"])
api_router.include_router(media_router, prefix="/media", tags=["Media"])
api_router.include_router(submit_task_router, prefix="/submit", tags=["Submission"])
api_router.include_router(wave_router, prefix="/wave", tags=["Global Wave"])
api_router.include_router(sanctuary_router, prefix="/sanctuary", tags=["Ocean Sanctuary"])
