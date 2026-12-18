# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""WAL-safe SQLite online backup, verification, and restore helpers."""

from __future__ import annotations

import hashlib
import re
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class BackupVerificationError(RuntimeError):
    """Raised when creating, verifying, or restoring a SQLite backup fails."""


@dataclass(frozen=True)
class BackupResult:
    backup_path: Path
    source_db_path: Path
    source_user_version: int
    backup_user_version: int
    size_bytes: int
    sha256_hash: str
    integrity_ok: bool
    foreign_keys_ok: bool
    created_at: str


_SAFE_LABEL_RE = re.compile(r"[^A-Za-z0-9_.-]+")


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65_536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_sqlite_backup(
    backup_path: Path | str,
    *,
    expected_user_version: int | None = None,
) -> dict[str, Any]:
    """Verify integrity_check, foreign_key_check, and user_version of a SQLite backup."""
    path = Path(backup_path)
    if not path.is_file():
        raise BackupVerificationError(f"Backup file does not exist: {path}")

    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(f"file:{path.resolve()}?mode=ro", uri=True)
        conn.execute("PRAGMA query_only = ON;")
        integrity_rows = conn.execute("PRAGMA integrity_check;").fetchall()
        integrity_ok = len(integrity_rows) == 1 and str(integrity_rows[0][0]).lower() == "ok"
        if not integrity_ok:
            raise BackupVerificationError(
                f"Backup integrity_check failed for {path}: {[tuple(r) for r in integrity_rows]}"
            )

        fk_rows = conn.execute("PRAGMA foreign_key_check;").fetchall()
        if fk_rows:
            raise BackupVerificationError(
                f"Backup foreign_key_check failed for {path}: {[tuple(r) for r in fk_rows]}"
            )

        actual_version = int(conn.execute("PRAGMA user_version;").fetchone()[0])
        if expected_user_version is not None and actual_version != expected_user_version:
            raise BackupVerificationError(
                f"Backup user_version mismatch for {path}: expected {expected_user_version}, got {actual_version}"
            )

        return {
            "backup_path": path,
            "user_version": actual_version,
            "integrity_ok": True,
            "foreign_keys_ok": True,
            "size_bytes": path.stat().st_size,
            "sha256_hash": _sha256_file(path),
        }
    except BackupVerificationError:
        raise
    except Exception as exc:
        raise BackupVerificationError(f"Failed verifying backup {path}: {exc}") from exc
    finally:
        if conn is not None:
            conn.close()


def create_wal_safe_sqlite_backup(
    source_db_path: Path | str,
    backup_dir: Path | str,
    *,
    label: str = "pre_migration",
    expected_user_version: int | None = None,
) -> BackupResult:
    """Create a WAL-consistent SQLite backup using sqlite3.Connection.backup() and verify it."""
    src_path = Path(source_db_path)
    if not src_path.is_file():
        raise BackupVerificationError(f"Source database does not exist: {src_path}")

    dest_dir = Path(backup_dir)
    if dest_dir.exists() and not dest_dir.is_dir():
        raise BackupVerificationError(f"Backup destination exists and is not a directory: {dest_dir}")
    try:
        dest_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise BackupVerificationError(f"Unable to create backup directory {dest_dir}: {exc}") from exc

    safe_label = _SAFE_LABEL_RE.sub("_", label).strip("_") or "backup"
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    dest_path = dest_dir / f"{src_path.stem}_{safe_label}_{stamp}.sqlite3"

    src_conn: sqlite3.Connection | None = None
    dst_conn: sqlite3.Connection | None = None
    source_version: int = 0
    try:
        src_conn = sqlite3.connect(str(src_path), timeout=10.0)
        source_version = int(src_conn.execute("PRAGMA user_version;").fetchone()[0])
        if expected_user_version is not None and source_version != expected_user_version:
            raise BackupVerificationError(
                f"Source database user_version {source_version} does not match expected pre-upgrade "
                f"version {expected_user_version}."
            )

        dst_conn = sqlite3.connect(str(dest_path), timeout=10.0)
        src_conn.backup(dst_conn)
        dst_conn.commit()
    except Exception as exc:
        if dst_conn is not None:
            try:
                dst_conn.close()
            except Exception:
                pass
            dst_conn = None
        if dest_path.exists():
            try:
                dest_path.unlink()
            except OSError:
                pass
        if isinstance(exc, BackupVerificationError):
            raise
        raise BackupVerificationError(
            f"WAL-safe sqlite3 backup failed from {src_path} to {dest_path}: {exc}"
        ) from exc
    finally:
        if dst_conn is not None:
            dst_conn.close()
        if src_conn is not None:
            src_conn.close()

    try:
        target_expected = expected_user_version if expected_user_version is not None else source_version
        verified = verify_sqlite_backup(dest_path, expected_user_version=target_expected)
    except Exception:
        if dest_path.exists():
            try:
                dest_path.unlink()
            except OSError:
                pass
        raise

    return BackupResult(
        backup_path=dest_path,
        source_db_path=src_path,
        source_user_version=source_version,
        backup_user_version=int(verified["user_version"]),
        size_bytes=int(verified["size_bytes"]),
        sha256_hash=str(verified["sha256_hash"]),
        integrity_ok=True,
        foreign_keys_ok=True,
        created_at=datetime.now(timezone.utc).isoformat(),
    )


def restore_sqlite_backup_into_connection(
    backup_path: Path | str,
    target_conn: sqlite3.Connection,
    *,
    expected_user_version: int | None = None,
) -> dict[str, Any]:
    """Verify a read-only backup and restore it safely into an already-open connection."""
    bkp_path = Path(backup_path)
    verified = verify_sqlite_backup(bkp_path, expected_user_version=expected_user_version)

    if target_conn.in_transaction:
        target_conn.rollback()

    bkp_conn: sqlite3.Connection | None = None
    try:
        bkp_conn = sqlite3.connect(f"file:{bkp_path.resolve()}?mode=ro", uri=True)
        bkp_conn.execute("PRAGMA query_only = ON;")
        bkp_conn.backup(target_conn)
        target_conn.commit()
    except Exception as exc:
        raise BackupVerificationError(
            f"Failed restoring verified backup {bkp_path} into connection: {exc}"
        ) from exc
    finally:
        if bkp_conn is not None:
            bkp_conn.close()

    restored_ver = int(target_conn.execute("PRAGMA user_version;").fetchone()[0])
    target_expected = expected_user_version if expected_user_version is not None else int(verified["user_version"])
    if restored_ver != target_expected:
        raise BackupVerificationError(
            f"Restored connection user_version mismatch: expected {target_expected}, got {restored_ver}."
        )
    return verified


def restore_sqlite_backup(
    backup_path: Path | str,
    target_db_path: Path | str,
) -> dict[str, Any]:
    """Verify a backup and restore it safely into target_db_path via sqlite3.Connection.backup()."""
    bkp_path = Path(backup_path)
    tgt_path = Path(target_db_path)
    verified = verify_sqlite_backup(bkp_path)
    expected_version = int(verified["user_version"])

    tgt_path.parent.mkdir(parents=True, exist_ok=True)
    src_conn: sqlite3.Connection | None = None
    tgt_conn: sqlite3.Connection | None = None
    try:
        src_conn = sqlite3.connect(f"file:{bkp_path.resolve()}?mode=ro", uri=True)
        src_conn.execute("PRAGMA query_only = ON;")
        tgt_conn = sqlite3.connect(str(tgt_path), timeout=10.0)
        src_conn.backup(tgt_conn)
        tgt_conn.commit()
    except Exception as exc:
        raise BackupVerificationError(
            f"Failed restoring backup {bkp_path} into {tgt_path}: {exc}"
        ) from exc
    finally:
        if tgt_conn is not None:
            tgt_conn.close()
        if src_conn is not None:
            src_conn.close()

    return verify_sqlite_backup(tgt_path, expected_user_version=expected_version)
