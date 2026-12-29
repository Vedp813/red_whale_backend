from __future__ import annotations

import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware

from api.health_probes.health import health_probe_router
from api.v1.api_v1 import api_router
from config.auth.firebase import initialise_firebase
from config.db.mongo_db import ensure_production_indexes


def is_production_env() -> bool:
    return (os.getenv("ENVIRONMENT") or "development").strip().lower() == "production"


def parse_cors_origins(is_prod: bool) -> list[str]:
    raw = (os.getenv("CORS_ORIGINS") or "").strip()
    if raw and raw != "*":
        return [item.strip() for item in raw.split(",") if item.strip()]
    if is_prod:
        # Never expose wildcard CORS in production
        return ["https://redwhale.app", "https://app.redwhale.app"]
    return ["http://localhost:3000", "http://localhost:8080", "http://127.0.0.1:8080"]


@asynccontextmanager
async def lifespan(app: FastAPI):
    initialise_firebase()
    await ensure_production_indexes()
    yield


def create_app(is_prod: bool | None = None) -> FastAPI:
    prod = is_production_env() if is_prod is None else is_prod

    application = FastAPI(
        title="Red Whale API",
        version="2.0.0",
        lifespan=lifespan,
        # Disable interactive docs & OpenAPI schema disclosure in production
        docs_url=None if prod else "/docs",
        redoc_url=None if prod else "/redoc",
        openapi_url=None if prod else "/openapi.json",
    )

    cors_origins = parse_cors_origins(prod)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "X-Timezone-Name",
            "X-Timezone-Offset-Minutes",
            "X-Idempotency-Key",
        ],
    )

    @application.middleware("http")
    async def attach_security_headers(request: Request, call_next) -> Response:
        response: Response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"
        if prod:
            response.headers["Strict-Transport-Security"] = "max-age=63072000; includeSubDomains"
        return response

    @application.get("/", tags=["Root"])
    async def root() -> dict[str, str]:
        return {"app": "Red Whale API", "version": "2.0.0", "status": "ok"}

    application.include_router(api_router, prefix="/api/v1")
    application.include_router(health_probe_router, prefix="/health", tags=["Health"])
    return application


app = create_app()
