# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""Minimal local configuration for Bazaar Lens (BL-02).

Note: No LLM provider is selected or defaulted in BL-02.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    sqlite_db_path: Path
    corpus_dir: Path
    api_host: str = "127.0.0.1"
    api_port: int = 8000


def load_settings(repo_root: Path | None = None) -> Settings:
    root = repo_root or Path(__file__).resolve().parents[3]
    db_rel = os.environ.get("BL_SQLITE_DB_PATH", "data/processed/bazaar_lens.sqlite3")
    corpus_rel = os.environ.get("BL_CORPUS_DIR", "data/processed/corpus")
    host = os.environ.get("BL_API_HOST", "127.0.0.1")
    port = int(os.environ.get("BL_API_PORT", "8000"))
    return Settings(
        sqlite_db_path=(root / db_rel).resolve(),
        corpus_dir=(root / corpus_rel).resolve(),
        api_host=host,
        api_port=port,
    )
