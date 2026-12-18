# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""SQLite connection management enforcing WAL, foreign keys, recursive triggers, and v5 schema."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from app.db.migrations import (
    CURRENT_SCHEMA_VERSION,
    migrate_bl05_v4_to_v5,
)

SCHEMA_PATH = Path(__file__).resolve().with_name("schema.sql")


class DatabaseConfigurationError(RuntimeError):
    """Raised when mandatory SQLite safety PRAGMAs cannot be configured and verified."""


def _configure_and_verify_connection(
    conn: sqlite3.Connection,
    *,
    busy_timeout_ms: int,
    is_memory: bool,
) -> None:
    """Enforce and verify foreign_keys, recursive_triggers, busy_timeout, WAL, and synchronous."""
    conn.execute("PRAGMA foreign_keys = ON;")
    fk_val = int(conn.execute("PRAGMA foreign_keys;").fetchone()[0])
    if fk_val != 1:
        raise DatabaseConfigurationError(
            f"Failed to enforce PRAGMA foreign_keys = ON; got {fk_val!r}."
        )

    conn.execute("PRAGMA recursive_triggers = ON;")
    rt_val = int(conn.execute("PRAGMA recursive_triggers;").fetchone()[0])
    if rt_val != 1:
        raise DatabaseConfigurationError(
            f"Failed to enforce PRAGMA recursive_triggers = ON; got {rt_val!r}."
        )

    conn.execute(f"PRAGMA busy_timeout = {busy_timeout_ms};")
    bt_val = int(conn.execute("PRAGMA busy_timeout;").fetchone()[0])
    if bt_val != busy_timeout_ms:
        raise DatabaseConfigurationError(
            f"Failed to enforce PRAGMA busy_timeout = {busy_timeout_ms}; got {bt_val!r}."
        )

    jm_row = conn.execute("PRAGMA journal_mode = WAL;").fetchone()
    jm_val = str(jm_row[0]).lower() if jm_row is not None else ""
    if not is_memory and jm_val != "wal":
        raise DatabaseConfigurationError(
            f"Failed to enforce PRAGMA journal_mode = WAL on file-backed DB; got {jm_val!r}."
        )

    conn.execute("PRAGMA synchronous = NORMAL;")
    sync_val = int(conn.execute("PRAGMA synchronous;").fetchone()[0])
    if sync_val != 1:
        raise DatabaseConfigurationError(
            f"Failed to enforce PRAGMA synchronous = NORMAL (1); got {sync_val!r}."
        )


def open_connection(
    db_path: Path | str,
    *,
    busy_timeout_ms: int = 10_000,
) -> sqlite3.Connection:
    """Open a SQLite connection with mandatory WAL, FK, recursive triggers, and busy timeout."""
    if isinstance(busy_timeout_ms, bool) or not isinstance(busy_timeout_ms, int) or busy_timeout_ms < 0:
        raise ValueError(f"busy_timeout_ms must be a non-negative integer; got {busy_timeout_ms!r}")

    target = str(db_path)
    is_memory = target == ":memory:"
    if not is_memory:
        Path(target).parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(target, timeout=busy_timeout_ms / 1000.0)
    try:
        conn.row_factory = sqlite3.Row
        _configure_and_verify_connection(
            conn,
            busy_timeout_ms=busy_timeout_ms,
            is_memory=is_memory,
        )
    except BaseException as exc:
        try:
            conn.close()
        except Exception as close_exc:
            exc.add_note(f"Cleanup warning: failed closing misconfigured SQLite connection: {close_exc!r}")
        if isinstance(exc, DatabaseConfigurationError):
            raise
        if isinstance(exc, sqlite3.Error):
            raise DatabaseConfigurationError(
                f"SQLite configuration verification failed for {target!r}: {exc}"
            ) from exc
        raise
    return conn


def init_schema(
    conn: sqlite3.Connection,
    *,
    backup_dir: Path | str | None = None,
) -> None:
    """Initialize a fresh v5 database or upgrade any existing database via the protected backup-first chain."""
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
        conn.execute("PRAGMA recursive_triggers = ON;")
        return

    # Always enter through migrate_bl05_v4_to_v5 so original-version backup runs BEFORE any earlier stage
    migrate_bl05_v4_to_v5(conn, backup_dir=backup_dir)

    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA recursive_triggers = ON;")
