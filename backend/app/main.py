"""FastAPI application entrypoint."""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .ai.crypto import SecretStore
from .ai.ratelimit import PerUserRateLimiter
from .config import Settings
from .database import init_db
from .routers import ai, projects
from .storage import LocalObjectStorage


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure a FastAPI instance."""
    resolved_settings = settings or Settings.from_env()

    @asynccontextmanager
    async def lifespan(app_instance: FastAPI):
        init_db(resolved_settings.db_path)
        app_instance.state.settings = resolved_settings
        app_instance.state.storage = LocalObjectStorage(resolved_settings.storage_root)
        app_instance.state.secrets = SecretStore.from_settings(resolved_settings.data_dir)
        app_instance.state.ai_rate_limiter = PerUserRateLimiter(
            max_requests=resolved_settings.ai_rate_limit_requests,
            window_seconds=resolved_settings.ai_rate_limit_window_seconds,
        )
        yield

    app = FastAPI(title="TexPad LaTeX Editor API", version="0.1.0", lifespan=lifespan)
    # Initialize immediately as well so TestClient without context manager or direct imports work safely
    init_db(resolved_settings.db_path)
    app.state.settings = resolved_settings
    app.state.storage = LocalObjectStorage(resolved_settings.storage_root)
    app.state.secrets = SecretStore.from_settings(resolved_settings.data_dir)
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
