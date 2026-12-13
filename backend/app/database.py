"""SQLite database helpers and schema management."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS projects (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    main_file TEXT NOT NULL DEFAULT 'main.tex',
    last_compile_status TEXT,
    last_compile_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS project_files (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    path TEXT NOT NULL,
    kind TEXT NOT NULL,
    content_type TEXT NOT NULL,
    size_bytes INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(project_id, path)
);

CREATE TABLE IF NOT EXISTS ai_settings (
    user_id TEXT PRIMARY KEY,
    mode TEXT NOT NULL DEFAULT 'cloud',
    cloud_provider TEXT NOT NULL DEFAULT 'openai',
    cloud_model TEXT NOT NULL DEFAULT 'gpt-4o-mini',
    cloud_base_url TEXT NOT NULL DEFAULT '',
    encrypted_cloud_key TEXT NOT NULL DEFAULT '',
    local_url TEXT NOT NULL DEFAULT '',
    local_model TEXT NOT NULL DEFAULT '',
    encrypted_local_token TEXT NOT NULL DEFAULT '',
    local_context_tokens INTEGER NOT NULL DEFAULT 4096,
    usage_count INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL
);
"""


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


def init_db(db_path: Path) -> None:
    """Create parent directories and initialize SQLite schema."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db_path) as conn:
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.executescript(SCHEMA_SQL)
        # Lightweight forward-compatible column migration for existing DBs
        cols = {
            row[1]
            for row in conn.execute("PRAGMA table_info(ai_settings)").fetchall()
        }
        if "cloud_base_url" not in cols:
            conn.execute(
                "ALTER TABLE ai_settings ADD COLUMN cloud_base_url TEXT NOT NULL DEFAULT ''"
            )
        conn.commit()


@contextmanager
def get_connection(db_path: Path) -> Iterator[sqlite3.Connection]:
    """Yield a SQLite connection with row dict access and foreign keys enabled."""
    conn = sqlite3.connect(db_path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
