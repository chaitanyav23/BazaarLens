# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""SQLite connection management enforcing WAL, foreign keys, and BL-04 v3 schema."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from app.db.migrations import (
    BL02_1_SCHEMA_VERSION,
    CURRENT_SCHEMA_VERSION,
    get_schema_version,
    migrate_bl02_1_to_bl04_v3,
    migrate_bl02_to_bl02_1,
)

SCHEMA_PATH = Path(__file__).resolve().with_name("schema.sql")


def open_connection(db_path: Path | str) -> sqlite3.Connection:
    """Open a SQLite connection with mandatory WAL and foreign-key enforcement."""
    target = str(db_path)
    if target != ":memory:":
        Path(target).parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(target)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA synchronous = NORMAL;")
    return conn


def init_schema(conn: sqlite3.Connection) -> None:
    """Initialize a fresh v3 database or migrate existing v1/v2 databases safely."""
    has_companies = (
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'companies'"
        ).fetchone()
        is not None
    )

    if not has_companies:
        ddl = SCHEMA_PATH.read_text(encoding="utf-8")
        conn.executescript(ddl)
        conn.execute(f"PRAGMA user_version = {CURRENT_SCHEMA_VERSION};")
        conn.execute("PRAGMA foreign_keys = ON;")
        return

    version = get_schema_version(conn)
    if version < BL02_1_SCHEMA_VERSION:
        migrate_bl02_to_bl02_1(conn)
    if get_schema_version(conn) < CURRENT_SCHEMA_VERSION:
        migrate_bl02_1_to_bl04_v3(conn)

    conn.execute("PRAGMA foreign_keys = ON;")
