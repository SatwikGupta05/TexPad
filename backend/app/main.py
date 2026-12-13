"""FastAPI application entrypoint."""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .config import Settings
from .database import init_db
from .routers import projects
from .storage import LocalObjectStorage


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure a FastAPI instance."""
    resolved_settings = settings or Settings.from_env()

    @asynccontextmanager
    async def lifespan(app_instance: FastAPI):
        init_db(resolved_settings.db_path)
        app_instance.state.settings = resolved_settings
        app_instance.state.storage = LocalObjectStorage(resolved_settings.storage_root)
        yield

    app = FastAPI(title="TexPad LaTeX Editor API", version="0.1.0", lifespan=lifespan)
    # Initialize immediately as well so TestClient without context manager or direct imports work safely
    init_db(resolved_settings.db_path)
    app.state.settings = resolved_settings
    app.state.storage = LocalObjectStorage(resolved_settings.storage_root)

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
    return app


app = create_app()
