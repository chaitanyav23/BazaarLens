# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""Hash-only user and session persistence helpers for Schema v5 LAN/public auth."""

from __future__ import annotations

import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from app.core.security import (
    generate_session_and_csrf_tokens,
    hash_password,
    sha256_hex,
)

VALID_USER_ROLES = frozenset({"ADMIN", "ANALYST", "VIEWER"})
MIN_PASSWORD_LENGTH = 12


def _utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def _iso_utc(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def create_user(
    conn: sqlite3.Connection,
    *,
    username: str,
    display_name: str,
    role: str,
    password: str,
    user_id: str | None = None,
) -> dict[str, Any]:
    """Create a user record storing only the scrypt password hash."""
    cleaned_username = username.strip().lower()
    if len(cleaned_username) < 3:
        raise ValueError("username must be at least 3 characters.")
    cleaned_display = display_name.strip()
    if not cleaned_display:
        raise ValueError("display_name must not be empty.")
    norm_role = role.strip().upper()
    if norm_role not in VALID_USER_ROLES:
        raise ValueError(f"role must be one of {sorted(VALID_USER_ROLES)}; got {role!r}.")
    if not isinstance(password, str) or len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"password must be at least {MIN_PASSWORD_LENGTH} characters.")

    uid = user_id or f"usr_{uuid.uuid4().hex[:16]}"
    pw_hash = hash_password(password)
    now = _iso_utc(_utc_now())

    started_tx = not conn.in_transaction
    if started_tx:
        conn.execute("BEGIN IMMEDIATE;")
    try:
        conn.execute(
            """
            INSERT INTO users (
                user_id, username, display_name, role, password_hash,
                is_active, row_version, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, 1, 1, ?, ?)
            """,
            (uid, cleaned_username, cleaned_display, norm_role, pw_hash, now, now),
        )
        if started_tx:
            conn.execute("COMMIT;")
    except BaseException:
        if started_tx and conn.in_transaction:
            conn.execute("ROLLBACK;")
        raise

    return {
        "user_id": uid,
        "username": cleaned_username,
        "display_name": cleaned_display,
        "role": norm_role,
        "is_active": True,
        "created_at": now,
        "updated_at": now,
    }


def get_user_for_login(
    conn: sqlite3.Connection,
    username: str,
) -> dict[str, Any] | None:
    """Fetch user record INCLUDING password_hash strictly for server-side verification."""
    cleaned = username.strip().lower()
    if not cleaned:
        return None
    row = conn.execute(
        """
        SELECT user_id, username, display_name, role, password_hash, is_active, created_at, updated_at
        FROM users
        WHERE username = ?
        """,
        (cleaned,),
    ).fetchone()
    return dict(row) if row is not None else None


def get_user_by_id(
    conn: sqlite3.Connection,
    user_id: str,
) -> dict[str, Any] | None:
    """Fetch safe user projection without password_hash."""
    row = conn.execute(
        """
        SELECT user_id, username, display_name, role, is_active, created_at, updated_at
        FROM users
        WHERE user_id = ?
        """,
        (user_id,),
    ).fetchone()
    if row is None:
        return None
    d = dict(row)
    d["is_active"] = bool(d["is_active"])
    return d


def create_session(
    conn: sqlite3.Connection,
    *,
    user_id: str,
    ttl_hours: int = 12,
    user_agent: str | None = None,
    client_ip: str | None = None,
) -> tuple[dict[str, Any], str, str]:
    """Persist a hash-only session and return ``(session_meta, raw_session_token, raw_csrf_token)``."""
    raw_session, token_hash, raw_csrf, csrf_hash = generate_session_and_csrf_tokens()
    now_dt = _utc_now()
    created_at = _iso_utc(now_dt)
    expires_at = _iso_utc(now_dt + timedelta(hours=ttl_hours))
    session_id = f"ses_{uuid.uuid4().hex[:16]}"
    safe_ua = (user_agent or "")[:255] or None
    safe_ip = (client_ip or "")[:64] or None

    started_tx = not conn.in_transaction
    if started_tx:
        conn.execute("BEGIN IMMEDIATE;")
    try:
        conn.execute(
            """
            INSERT INTO sessions (
                session_id, user_id, token_sha256, csrf_token_sha256,
                created_at, expires_at, last_seen_at, revoked_at,
                user_agent, client_ip
            ) VALUES (?, ?, ?, ?, ?, ?, ?, NULL, ?, ?)
            """,
            (
                session_id,
                user_id,
                token_hash,
                csrf_hash,
                created_at,
                expires_at,
                created_at,
                safe_ua,
                safe_ip,
            ),
        )
        if started_tx:
            conn.execute("COMMIT;")
    except BaseException:
        if started_tx and conn.in_transaction:
            conn.execute("ROLLBACK;")
        raise

    meta = {
        "session_id": session_id,
        "user_id": user_id,
        "created_at": created_at,
        "expires_at": expires_at,
    }
    return meta, raw_session, raw_csrf


def get_active_session_by_token(
    conn: sqlite3.Connection,
    raw_session_token: str,
    *,
    touch: bool = True,
) -> dict[str, Any] | None:
    """Resolve an active, unexpired, non-revoked session from a raw cookie token."""
    if not raw_session_token:
        return None
    token_hash = sha256_hex(raw_session_token)
    now_iso = _iso_utc(_utc_now())

    row = conn.execute(
        """
        SELECT
            s.session_id, s.user_id, s.csrf_token_sha256, s.created_at, s.expires_at,
            s.last_seen_at, u.username, u.display_name, u.role, u.is_active
        FROM sessions AS s
        JOIN users AS u ON u.user_id = s.user_id
        WHERE s.token_sha256 = ?
          AND s.revoked_at IS NULL
          AND s.expires_at > ?
          AND u.is_active = 1
        """,
        (token_hash, now_iso),
    ).fetchone()
    if row is None:
        return None

    result = dict(row)
    result["is_active"] = bool(result["is_active"])

    if touch:
        started_tx = not conn.in_transaction
        if started_tx:
            conn.execute("BEGIN IMMEDIATE;")
        try:
            conn.execute(
                "UPDATE sessions SET last_seen_at = ? WHERE session_id = ? AND revoked_at IS NULL",
                (now_iso, result["session_id"]),
            )
            if started_tx:
                conn.execute("COMMIT;")
        except BaseException:
            if started_tx and conn.in_transaction:
                conn.execute("ROLLBACK;")
            raise
        result["last_seen_at"] = now_iso

    return result


def rotate_session_csrf_token(
    conn: sqlite3.Connection,
    *,
    session_id: str,
) -> str:
    """Replace stored CSRF hash with a freshly generated token and return the raw token once."""
    _, _, raw_csrf, csrf_hash = generate_session_and_csrf_tokens()
    now_iso = _iso_utc(_utc_now())

    started_tx = not conn.in_transaction
    if started_tx:
        conn.execute("BEGIN IMMEDIATE;")
    try:
        cur = conn.execute(
            """
            UPDATE sessions
            SET csrf_token_sha256 = ?, last_seen_at = ?
            WHERE session_id = ? AND revoked_at IS NULL
            """,
            (csrf_hash, now_iso, session_id),
        )
        if cur.rowcount != 1:
            raise ValueError(f"Active session {session_id!r} not found for CSRF rotation.")
        if started_tx:
            conn.execute("COMMIT;")
    except BaseException:
        if started_tx and conn.in_transaction:
            conn.execute("ROLLBACK;")
        raise
    return raw_csrf


def revoke_session(conn: sqlite3.Connection, *, session_id: str) -> bool:
    """Mark a session as revoked idempotently."""
    now_iso = _iso_utc(_utc_now())
    started_tx = not conn.in_transaction
    if started_tx:
        conn.execute("BEGIN IMMEDIATE;")
    try:
        cur = conn.execute(
            """
            UPDATE sessions
            SET revoked_at = COALESCE(revoked_at, ?), last_seen_at = ?
            WHERE session_id = ?
            """,
            (now_iso, now_iso, session_id),
        )
        changed = cur.rowcount == 1
        if started_tx:
            conn.execute("COMMIT;")
        return changed
    except BaseException:
        if started_tx and conn.in_transaction:
            conn.execute("ROLLBACK;")
        raise
