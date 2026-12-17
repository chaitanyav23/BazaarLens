# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""Official BL-01 manifest loader, SHA-256 verifier, and idempotent document registration (BL-03)."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.core.section_classification import DocumentType
from app.db.repository import insert_company, insert_source_document

INFOSYS_COMPANY_ID = "comp_infy"
INFOSYS_LEGAL_NAME = "Infosys Limited"
INFOSYS_ISIN = "INE009A01021"
INFOSYS_NSE_SYMBOL = "INFY"
INFOSYS_BSE_SCRIP_CODE = "500209"
INFOSYS_SECTOR = "Information Technology"

_MANIFEST_DOC_TYPE_MAP: dict[str, DocumentType] = {
    "QUARTERLY_FINANCIAL_RESULTS_AND_RELEASE_BUNDLE": DocumentType.QUARTERLY_FINANCIAL_RESULTS,
    "QUARTERLY_FINANCIAL_RESULTS": DocumentType.QUARTERLY_FINANCIAL_RESULTS,
    "QUARTERLY_FINANCIAL_RESULTS_SUPPLEMENT": DocumentType.QUARTERLY_FINANCIAL_RESULTS,
    "INVESTOR_PRESENTATION": DocumentType.INVESTOR_PRESENTATION,
    "ANNUAL_REPORT": DocumentType.ANNUAL_REPORT_SECTION,
    "ANNUAL_REPORT_SECTION": DocumentType.ANNUAL_REPORT_SECTION,
}


class ManifestIntegrityError(ValueError):
    """Raised when a local PDF fails SHA-256, size, existence, or scope verification."""


@dataclass(frozen=True)
class ManifestDocument:
    doc_id: str
    company: str
    nse_symbol: str
    bse_scrip_code: str
    document_title: str
    manifest_document_type: str
    canonical_document_type: DocumentType
    source_organisation_raw: str
    canonical_source_org: str
    source_url: str
    publication_date: str
    reporting_period_raw: str
    canonical_financial_year: str
    canonical_reporting_period: str
    reporting_basis_scope: str
    local_rel_path: str
    retrieved_at_utc: str
    file_size_bytes: int
    page_count: int
    sha256_checksum: str
    prototype_role: str


@dataclass(frozen=True)
class VerifiedLocalDocument:
    manifest_doc: ManifestDocument
    absolute_path: Path
    verified_sha256: str
    verified_size_bytes: int


def compute_file_sha256(file_path: Path) -> str:
    """Stream-compute SHA-256 digest of a local file without modifying it."""
    digest = hashlib.sha256()
    with file_path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _parse_canonical_period(reporting_period_raw: str) -> tuple[str, str]:
    """Extract (financial_year, reporting_period) e.g. ('FY2027', 'FY2027-Q2') from manifest text."""
    match = re.search(r"\b(FY\d{4})-(Q[1-4]|FY)\b", reporting_period_raw)
    if not match:
        raise ManifestIntegrityError(
            f"Cannot parse canonical reporting period from manifest value: {reporting_period_raw!r}"
        )
    return match.group(1), f"{match.group(1)}-{match.group(2)}"


def _normalise_source_org(raw_org: str) -> str:
    upper = raw_org.upper()
    if "NSE" in upper:
        return "NSE"
    if "BSE" in upper:
        return "BSE"
    if "IR" in upper or "INVESTOR" in upper:
        return "COMPANY_IR"
    return "USER_UPLOAD"


def _normalise_basis_scope(raw_basis: str) -> str:
    upper = raw_basis.upper()
    if "BOTH" in upper or ("CONSOLIDATED" in upper and "STANDALONE" in upper):
        return "BOTH"
    if "CONSOLIDATED" in upper:
        return "CONSOLIDATED"
    if "STANDALONE" in upper:
        return "STANDALONE"
    return "NARRATIVE"


def load_infosys_manifest_documents(manifest_path: Path) -> list[ManifestDocument]:
    """Load strictly the verified Infosys entries from BL-01 data/samples/manifest.json."""
    raw: dict[str, Any] = json.loads(manifest_path.read_text(encoding="utf-8"))
    entries = raw.get("verified_local_documents", [])
    docs: list[ManifestDocument] = []
    for entry in entries:
        if entry.get("nse_symbol") != INFOSYS_NSE_SYMBOL:
            continue
        raw_type = str(entry["document_type"])
        if raw_type not in _MANIFEST_DOC_TYPE_MAP:
            raise ManifestIntegrityError(f"Unsupported manifest document_type: {raw_type!r}")
        fy, period = _parse_canonical_period(str(entry["reporting_period"]))
        docs.append(
            ManifestDocument(
                doc_id=str(entry["doc_id"]),
                company=str(entry["company"]),
                nse_symbol=str(entry["nse_symbol"]),
                bse_scrip_code=str(entry["bse_scrip_code"]),
                document_title=str(entry["document_title"]),
                manifest_document_type=raw_type,
                canonical_document_type=_MANIFEST_DOC_TYPE_MAP[raw_type],
                source_organisation_raw=str(entry["source_organisation"]),
                canonical_source_org=_normalise_source_org(str(entry["source_organisation"])),
                source_url=str(entry["source_url"]),
                publication_date=str(entry["publication_date"]),
                reporting_period_raw=str(entry["reporting_period"]),
                canonical_financial_year=fy,
                canonical_reporting_period=period,
                reporting_basis_scope=_normalise_basis_scope(str(entry["reporting_basis"])),
                local_rel_path=str(entry["local_rel_path"]),
                retrieved_at_utc=str(entry["retrieved_at_utc"]),
                file_size_bytes=int(entry["file_size_bytes"]),
                page_count=int(entry["page_count"]),
                sha256_checksum=str(entry["sha256_checksum"]),
                prototype_role=str(entry["prototype_role"]),
            )
        )
    return docs


def verify_manifest_document(
    repo_root: Path, manifest_doc: ManifestDocument
) -> VerifiedLocalDocument:
    """Verify PDF existence, magic header, byte size, and SHA-256 against the BL-01 manifest."""
    if manifest_doc.nse_symbol != INFOSYS_NSE_SYMBOL:
        raise ManifestIntegrityError(
            f"BL-03 is restricted to Infosys ({INFOSYS_NSE_SYMBOL}); refused {manifest_doc.nse_symbol!r}."
        )

    abs_path = (repo_root / manifest_doc.local_rel_path).resolve()
    if not abs_path.exists() or not abs_path.is_file():
        raise ManifestIntegrityError(f"Local PDF missing: {abs_path}")

    with abs_path.open("rb") as handle:
        header = handle.read(5)
    if header != b"%PDF-":
        raise ManifestIntegrityError(f"File does not begin with %PDF- signature: {abs_path}")

    actual_size = abs_path.stat().st_size
    if actual_size != manifest_doc.file_size_bytes:
        raise ManifestIntegrityError(
            f"Byte size mismatch for {manifest_doc.doc_id}: "
            f"expected {manifest_doc.file_size_bytes}, got {actual_size}."
        )

    actual_sha = compute_file_sha256(abs_path)
    if actual_sha.lower() != manifest_doc.sha256_checksum.lower():
        raise ManifestIntegrityError(
            f"SHA-256 mismatch for {manifest_doc.doc_id}: "
            f"expected {manifest_doc.sha256_checksum}, got {actual_sha}."
        )

    return VerifiedLocalDocument(
        manifest_doc=manifest_doc,
        absolute_path=abs_path,
        verified_sha256=actual_sha,
        verified_size_bytes=actual_size,
    )


def ensure_infosys_company_registered(conn: sqlite3.Connection) -> str:
    """Idempotently register Infosys Limited in `companies`."""
    existing = conn.execute(
        "SELECT company_id FROM companies WHERE company_id = ?",
        (INFOSYS_COMPANY_ID,),
    ).fetchone()
    if existing is None:
        insert_company(
            conn,
            company_id=INFOSYS_COMPANY_ID,
            legal_name=INFOSYS_LEGAL_NAME,
            isin=INFOSYS_ISIN,
            nse_symbol=INFOSYS_NSE_SYMBOL,
            bse_scrip_code=INFOSYS_BSE_SCRIP_CODE,
            sector=INFOSYS_SECTOR,
            fy_end_month=3,
            default_reporting_basis="CONSOLIDATED",
            created_at=datetime.now(timezone.utc).isoformat(),
        )
    return INFOSYS_COMPANY_ID


def find_existing_document_by_sha256(
    conn: sqlite3.Connection, sha256_hash: str
) -> sqlite3.Row | None:
    """Return existing `source_documents` row if this PDF digest was already ingested."""
    return conn.execute(
        "SELECT document_id, ingestion_status, page_count FROM source_documents WHERE sha256_hash = ?",
        (sha256_hash,),
    ).fetchone()


def register_verified_document(
    conn: sqlite3.Connection,
    verified: VerifiedLocalDocument,
    *,
    actual_page_count: int,
    ingestion_status: str,
    status_notes: str | None = None,
) -> tuple[str, bool]:
    """Register a verified PDF in `source_documents`, preventing duplicate ingestion by SHA-256.

    Returns (document_id, was_duplicate).
    """
    existing = find_existing_document_by_sha256(conn, verified.verified_sha256)
    if existing is not None:
        return str(existing["document_id"]), True

    doc = verified.manifest_doc
    ensure_infosys_company_registered(conn)
    insert_source_document(
        conn,
        document_id=doc.doc_id,
        company_id=INFOSYS_COMPANY_ID,
        source_organisation=doc.canonical_source_org,
        source_url=doc.source_url,
        original_filename=Path(doc.local_rel_path).name,
        document_type=doc.canonical_document_type.value,
        published_at=doc.publication_date,
        retrieved_at=doc.retrieved_at_utc,
        financial_year=doc.canonical_financial_year,
        reporting_period=doc.canonical_reporting_period,
        reporting_basis_scope=doc.reporting_basis_scope,
        sha256_hash=verified.verified_sha256,
        storage_rel_path=doc.local_rel_path,
        page_count=actual_page_count,
        ingestion_status=ingestion_status,
        status_notes=status_notes,
    )
    return doc.doc_id, False
