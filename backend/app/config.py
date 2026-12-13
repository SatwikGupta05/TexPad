"""Application configuration settings."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    db_path: Path
    storage_root: Path
    max_image_size_bytes: int
    compile_timeout_seconds: int
    latexmk_bin: str
    ai_cloud_timeout_seconds: float = 30.0
    ai_local_timeout_seconds: float = 15.0
    ai_chat_cloud_timeout_seconds: float = 90.0
    ai_chat_local_timeout_seconds: float = 45.0
    ai_rate_limit_requests: int = 20
    ai_rate_limit_window_seconds: int = 60

    @classmethod
    def from_env(cls) -> "Settings":
        data_dir = Path(os.environ.get("PRISM_DATA_DIR", str(BASE_DIR / "data")))
        db_path = Path(os.environ.get("PRISM_DB_PATH", str(data_dir / "prism.db")))
        storage_root = Path(os.environ.get("PRISM_STORAGE_ROOT", str(data_dir / "storage")))
        max_image_size_bytes = int(
            os.environ.get("PRISM_MAX_IMAGE_BYTES", str(10 * 1024 * 1024))
        )
        compile_timeout_seconds = int(
            os.environ.get("PRISM_COMPILE_TIMEOUT", "30")
        )
        latexmk_bin = os.environ.get("PRISM_LATEXMK_BIN", "latexmk")
        ai_cloud_timeout_seconds = float(
            os.environ.get("PRISM_AI_CLOUD_TIMEOUT", "30")
        )
        ai_local_timeout_seconds = float(
            os.environ.get("PRISM_AI_LOCAL_TIMEOUT", "15")
        )
        ai_chat_cloud_timeout_seconds = float(
            os.environ.get("PRISM_AI_CHAT_CLOUD_TIMEOUT", "90")
        )
        ai_chat_local_timeout_seconds = float(
            os.environ.get("PRISM_AI_CHAT_LOCAL_TIMEOUT", "45")
        )
        ai_rate_limit_requests = int(
            os.environ.get("PRISM_AI_RATE_LIMIT_REQUESTS", "20")
        )
        ai_rate_limit_window_seconds = int(
            os.environ.get("PRISM_AI_RATE_LIMIT_WINDOW", "60")
        )
        return cls(
            data_dir=data_dir,
            db_path=db_path,
            storage_root=storage_root,
            max_image_size_bytes=max_image_size_bytes,
            compile_timeout_seconds=compile_timeout_seconds,
            latexmk_bin=latexmk_bin,
            ai_cloud_timeout_seconds=ai_cloud_timeout_seconds,
            ai_local_timeout_seconds=ai_local_timeout_seconds,
            ai_chat_cloud_timeout_seconds=ai_chat_cloud_timeout_seconds,
            ai_chat_local_timeout_seconds=ai_chat_local_timeout_seconds,
            ai_rate_limit_requests=ai_rate_limit_requests,
            ai_rate_limit_window_seconds=ai_rate_limit_window_seconds,
        )
