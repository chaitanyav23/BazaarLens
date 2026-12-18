# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""CSRF origin policy, hash-only session/CSRF tokens, and scrypt password validation (FA-3)."""

from __future__ import annotations

import hashlib
import hmac
import secrets
from urllib.parse import urlsplit


class TrustedOriginConfigError(ValueError):
    """Raised when BL_TRUSTED_ORIGINS contains invalid, empty, or wildcard entries."""


class CSRFOriginError(PermissionError):
    """Raised when a state-changing request fails strict trusted-origin validation."""


class PasswordHashConfigError(ValueError):
    """Raised when password hashing parameters violate minimum security bounds."""


MIN_SCRYPT_N = 16_384  # 2**14
MIN_SCRYPT_R = 8
MIN_SCRYPT_P = 1
REQUIRED_SCRYPT_DKLEN = 32
MAX_SCRYPT_MEM = 32 * 1024 * 1024  # 32 MiB

DEFAULT_SCRYPT_N = 16_384
DEFAULT_SCRYPT_R = 8
DEFAULT_SCRYPT_P = 1


def _normalize_origin(raw_origin: str, *, strict_origin_only: bool) -> str:
    candidate = raw_origin.strip()
    if not candidate:
        raise ValueError("Origin value is empty.")
    if candidate.lower() == "null":
        raise ValueError("Opaque 'null' origin is prohibited.")
    if "*" in candidate:
        raise ValueError(f"Wildcard origins are prohibited: {candidate!r}")

    parsed = urlsplit(candidate)
    scheme = parsed.scheme.lower()
    if scheme not in {"http", "https"}:
        raise ValueError(f"Unsupported origin scheme in {candidate!r}; only http/https allowed.")
    if not parsed.hostname:
        raise ValueError(f"Missing hostname in origin/URL {candidate!r}.")
    if parsed.username or parsed.password:
        raise ValueError(f"Userinfo is prohibited in origin/URL {candidate!r}.")

    if strict_origin_only:
        if parsed.path not in {"", "/"} or parsed.query or parsed.fragment:
            raise ValueError(f"Trusted origin must not contain path, query, or fragment: {candidate!r}")
        if parsed.path == "/":
            raise ValueError(f"Trusted origin must not include trailing slash/path: {candidate!r}")

    try:
        port = parsed.port
    except ValueError as exc:
        raise ValueError(f"Malformed port in origin/URL {candidate!r}: {exc}") from exc

    host = parsed.hostname.lower()
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"

    is_default_port = (scheme == "http" and port == 80) or (scheme == "https" and port == 443)
    if port is None or is_default_port:
        return f"{scheme}://{host}"
    return f"{scheme}://{host}:{port}"


def parse_trusted_origins(raw: str | None) -> frozenset[str]:
    """Parse explicit BL_TRUSTED_ORIGINS CSV into canonical scheme://host[:port] entries."""
    if raw is None or not raw.strip():
        raise TrustedOriginConfigError(
            "BL_TRUSTED_ORIGINS must define at least one explicit trusted origin."
        )

    origins: list[str] = []
    for part in raw.split(","):
        cleaned = part.strip()
        if not cleaned:
            raise TrustedOriginConfigError(
                f"BL_TRUSTED_ORIGINS contains an empty entry in {raw!r}."
            )
        try:
            origins.append(_normalize_origin(cleaned, strict_origin_only=True))
        except ValueError as exc:
            raise TrustedOriginConfigError(f"Invalid trusted origin {cleaned!r}: {exc}") from exc

    return frozenset(origins)


def validate_csrf_origin(
    *,
    origin_header: str | None,
    referer_header: str | None,
    trusted_origins: frozenset[str],
) -> str:
    """Validate browser Origin/Referer strictly against BL_TRUSTED_ORIGINS.

    Never reads or trusts Host or X-Forwarded-Host headers, and strictly rejects
    requests where both Origin and Referer are absent, blank, malformed, or 'null'.
    """
    if not trusted_origins:
        raise CSRFOriginError("Trusted-origin allowlist is empty; rejecting state-changing request.")

    if origin_header is not None and origin_header.strip() != "":
        try:
            normalized = _normalize_origin(origin_header, strict_origin_only=True)
        except ValueError as exc:
            raise CSRFOriginError(f"Rejected Origin header {origin_header!r}: {exc}") from exc
        if normalized not in trusted_origins:
            raise CSRFOriginError(
                f"Origin {normalized!r} is not in configured BL_TRUSTED_ORIGINS."
            )
        return normalized

    if referer_header is not None and referer_header.strip() != "":
        try:
            normalized = _normalize_origin(referer_header, strict_origin_only=False)
        except ValueError as exc:
            raise CSRFOriginError(f"Rejected Referer header {referer_header!r}: {exc}") from exc
        if normalized not in trusted_origins:
            raise CSRFOriginError(
                f"Referer origin {normalized!r} is not in configured BL_TRUSTED_ORIGINS."
            )
        return normalized

    raise CSRFOriginError(
        "Missing both Origin and Referer headers on state-changing request."
    )


def sha256_hex(raw_token: str) -> str:
    """Return 64-char lowercase SHA-256 hex digest of a non-empty token."""
    if not raw_token:
        raise ValueError("Token must be a non-empty string.")
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def generate_session_and_csrf_tokens() -> tuple[str, str, str, str]:
    """Generate raw session/CSRF tokens alongside SHA-256 hashes for database persistence."""
    raw_session = secrets.token_urlsafe(32)
    raw_csrf = secrets.token_urlsafe(32)
    return (
        raw_session,
        sha256_hex(raw_session),
        raw_csrf,
        sha256_hex(raw_csrf),
    )


def verify_csrf_double_submit(
    *,
    stored_csrf_token_sha256: str,
    presented_csrf_header: str | None,
    presented_csrf_cookie: str | None = None,
) -> bool:
    """Constant-time double-submit validation using only the stored CSRF SHA-256 digest."""
    if not stored_csrf_token_sha256 or not presented_csrf_header:
        return False
    if presented_csrf_cookie is not None:
        if not presented_csrf_cookie:
            return False
        if not hmac.compare_digest(presented_csrf_header, presented_csrf_cookie):
            return False
    return hmac.compare_digest(sha256_hex(presented_csrf_header), stored_csrf_token_sha256)


def validate_scrypt_params(
    *,
    n: int,
    r: int,
    p: int,
    dklen: int = REQUIRED_SCRYPT_DKLEN,
) -> None:
    """Validate scrypt work factors against minimum security floors and memory cap."""
    for name, val in (("n", n), ("r", r), ("p", p), ("dklen", dklen)):
        if isinstance(val, bool) or not isinstance(val, int) or val <= 0:
            raise PasswordHashConfigError(f"scrypt parameter {name} must be a positive int; got {val!r}")

    if n < MIN_SCRYPT_N or (n & (n - 1)) != 0:
        raise PasswordHashConfigError(
            f"scrypt parameter N={n} must be a power of 2 and >= {MIN_SCRYPT_N}."
        )
    if r < MIN_SCRYPT_R:
        raise PasswordHashConfigError(f"scrypt parameter r={r} must be >= {MIN_SCRYPT_R}.")
    if p < MIN_SCRYPT_P:
        raise PasswordHashConfigError(f"scrypt parameter p={p} must be >= {MIN_SCRYPT_P}.")
    if dklen != REQUIRED_SCRYPT_DKLEN:
        raise PasswordHashConfigError(
            f"scrypt dklen={dklen} must equal {REQUIRED_SCRYPT_DKLEN}."
        )
    estimated_mem = 128 * n * r * p
    if estimated_mem > MAX_SCRYPT_MEM:
        raise PasswordHashConfigError(
            f"scrypt memory requirement {estimated_mem} bytes exceeds MAX_SCRYPT_MEM={MAX_SCRYPT_MEM}."
        )


def hash_password(
    password: str,
    *,
    n: int = DEFAULT_SCRYPT_N,
    r: int = DEFAULT_SCRYPT_R,
    p: int = DEFAULT_SCRYPT_P,
) -> str:
    """Hash a non-empty password using hashlib.scrypt with validated parameters."""
    if not isinstance(password, str) or not password:
        raise PasswordHashConfigError("Password must be a non-empty string.")
    validate_scrypt_params(n=n, r=r, p=p, dklen=REQUIRED_SCRYPT_DKLEN)

    salt = secrets.token_bytes(16)
    derived = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=n,
        r=r,
        p=p,
        maxmem=MAX_SCRYPT_MEM,
        dklen=REQUIRED_SCRYPT_DKLEN,
    )
    return f"scrypt$n={n}$r={r}$p={p}${salt.hex()}${derived.hex()}"


def verify_password(password: str, encoded_hash: str) -> bool:
    """Verify a plaintext password against a validated scrypt hash string."""
    if not isinstance(password, str) or not password or not isinstance(encoded_hash, str):
        return False

    parts = encoded_hash.split("$")
    if len(parts) != 6 or parts[0] != "scrypt":
        return False
    try:
        n_part, r_part, p_part = parts[1], parts[2], parts[3]
        if not (n_part.startswith("n=") and r_part.startswith("r=") and p_part.startswith("p=")):
            return False
        n = int(n_part[2:])
        r = int(r_part[2:])
        p = int(p_part[2:])
        salt = bytes.fromhex(parts[4])
        expected = bytes.fromhex(parts[5])
    except ValueError:
        return False

    if len(salt) < 16 or len(expected) != REQUIRED_SCRYPT_DKLEN:
        return False
    try:
        validate_scrypt_params(n=n, r=r, p=p, dklen=len(expected))
    except PasswordHashConfigError:
        return False

    candidate = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=n,
        r=r,
        p=p,
        maxmem=MAX_SCRYPT_MEM,
        dklen=REQUIRED_SCRYPT_DKLEN,
    )
    return hmac.compare_digest(candidate, expected)
