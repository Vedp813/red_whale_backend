"""
Minimal sanitized health probe endpoint for Render / Docker / uptime monitors.
Never leaks database driver names, stack traces, or internal environment details.
"""

from __future__ import annotations

from fastapi import APIRouter

health_probe_router = APIRouter()


@health_probe_router.get("", status_code=200)
@health_probe_router.get("/", status_code=200, include_in_schema=False)
async def health_probe() -> dict[str, str]:
    return {"status": "ok"}
