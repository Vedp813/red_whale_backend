"""
Health probe endpoints for Render / Docker / uptime monitors.
Supports both /health and /health/ without rate-limiting so platform health checks never receive 429.
"""

from fastapi import APIRouter

from config.db.mongo_db import USING_MONGODB

health_probe_router = APIRouter()


@health_probe_router.get("", status_code=200)
@health_probe_router.get("/", status_code=200, include_in_schema=False)
async def health_probe():
    return {
        "status": "healthy",
        "detail": "all is well",
        "database": "mongodb" if USING_MONGODB else "in_memory",
        "message": "Redwhale's backend is running chakachak",
    }
