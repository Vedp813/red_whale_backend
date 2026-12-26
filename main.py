import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from api.health_probes.health import health_probe_router
from api.v1.api_v1 import api_router
from config.auth.firebase import initialise_firebase


def _parse_cors_origins() -> list[str]:
    raw = (os.getenv("CORS_ORIGINS") or "*").strip()
    if raw == "*":
        return ["*"]
    return [item.strip() for item in raw.split(",") if item.strip()]


@asynccontextmanager
async def lifespan(app: FastAPI):
    initialise_firebase()
    yield


app = FastAPI(title="Red Whale API", version="1.0.0", lifespan=lifespan)

cors_origins = _parse_cors_origins()
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials=(cors_origins != ["*"]),
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/", tags=["Root"])
async def root():
    return {"app": "Red Whale API", "status": "running", "docs": "/docs"}


app.include_router(api_router, prefix="/api/v1")
app.include_router(health_probe_router, prefix="/health", tags=["Health"])
