"""Stateless FastAPI application entrypoint."""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .ai.ratelimit import PerUserRateLimiter
from .config import Settings
from .routers import ai, projects


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure a stateless FastAPI instance."""
    resolved_settings = settings or Settings.from_env()

    @asynccontextmanager
    async def lifespan(app_instance: FastAPI):
        app_instance.state.settings = resolved_settings
        app_instance.state.ai_rate_limiter = PerUserRateLimiter(
            max_requests=resolved_settings.ai_rate_limit_requests,
            window_seconds=resolved_settings.ai_rate_limit_window_seconds,
        )
        yield

    app = FastAPI(title="TexPad LaTeX Editor API", version="0.2.0", lifespan=lifespan)
    app.state.settings = resolved_settings
    app.state.ai_rate_limiter = PerUserRateLimiter(
        max_requests=resolved_settings.ai_rate_limit_requests,
        window_seconds=resolved_settings.ai_rate_limit_window_seconds,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/api/health")
    def health_check() -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(projects.router)
    app.include_router(ai.router)
    return app


app = create_app()
