# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""Deterministic SQLite FTS5 query parser and sanitiser for BL-05.2.

Enforces strict conjunction semantics, rejects unsupported operators or malformed
FTS5 syntax explicitly without broadening queries or leaking SQL/FTS syntax errors,
and safely quotes punctuation-bearing financial tokens for unicode61 matching.
"""

from __future__ import annotations

import re

from app.retrieval.models import ParsedFTSQuery, QueryStatus

MAX_QUERY_LENGTH = 500
MAX_QUERY_TERMS = 32

_FTS_COLUMN_FILTER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*:\S+$")
_UNSUPPORTED_NEAR_RE = re.compile(r"^NEAR(?:/\d+)?$")


def _quote_fts5_term(text: str) -> str:
    escaped = text.replace('"', '""')
    return f'"{escaped}"'


def parse_fts5_query(raw_query: str) -> ParsedFTSQuery:
    """Parse and deterministically sanitise a user query into a safe FTS5 MATCH expression."""
    if not isinstance(raw_query, str):
        return ParsedFTSQuery(
            raw_query=str(raw_query),
            status=QueryStatus.MALFORMED_REJECTED,
            error_reason="Search query must be a string.",
        )

    stripped = raw_query.strip()
    if not stripped:
        return ParsedFTSQuery(
            raw_query=raw_query,
            status=QueryStatus.EMPTY,
            error_reason="Search query is empty or contains only whitespace.",
        )

    if len(stripped) > MAX_QUERY_LENGTH:
        return ParsedFTSQuery(
            raw_query=raw_query,
            status=QueryStatus.MALFORMED_REJECTED,
            error_reason=f"Search query exceeds maximum length of {MAX_QUERY_LENGTH} characters.",
        )

    # First pass: split into ordered segments ("PHRASE", text) and ("UNQUOTED", text),
    # enforcing balanced double quotes and rejecting empty phrases.
    segments: list[tuple[str, str]] = []
    pos = 0
    length = len(stripped)
    while pos < length:
        quote_idx = stripped.find('"', pos)
        if quote_idx == -1:
            tail = stripped[pos:].strip()
            if tail:
                segments.append(("UNQUOTED", tail))
            break

        before = stripped[pos:quote_idx].strip()
        if before:
            segments.append(("UNQUOTED", before))

        end_idx = stripped.find('"', quote_idx + 1)
        if end_idx == -1:
            return ParsedFTSQuery(
                raw_query=raw_query,
                status=QueryStatus.MALFORMED_REJECTED,
                error_reason="Unbalanced double quote in search query.",
            )

        phrase_inner = stripped[quote_idx + 1 : end_idx].strip()
        if not phrase_inner:
            return ParsedFTSQuery(
                raw_query=raw_query,
                status=QueryStatus.MALFORMED_REJECTED,
                error_reason="Empty quoted phrase is not permitted.",
            )
        segments.append(("PHRASE", phrase_inner))
        pos = end_idx + 1

    # Second pass: inspect unquoted segments for forbidden FTS5 syntax and extract ordered items.
    ordered_items: list[tuple[str, str]] = []
    tokens: list[str] = []
    phrases: list[str] = []
    warnings: list[str] = []
    paren_depth = 0
    saw_parens = False

    for seg_kind, seg_text in segments:
        if seg_kind == "PHRASE":
            if not any(ch.isalnum() for ch in seg_text):
                warnings.append(f"Ignored quoted phrase without searchable characters: {seg_text!r}.")
                continue
            phrases.append(seg_text)
            ordered_items.append(("TERM", _quote_fts5_term(seg_text)))
            continue

        if "{" in seg_text or "}" in seg_text:
            return ParsedFTSQuery(
                raw_query=raw_query,
                status=QueryStatus.MALFORMED_REJECTED,
                error_reason="FTS5 column-filter braces '{' and '}' are not permitted.",
            )
        if "*" in seg_text or "^" in seg_text:
            return ParsedFTSQuery(
                raw_query=raw_query,
                status=QueryStatus.MALFORMED_REJECTED,
                error_reason="FTS5 wildcard '*' and initial-token '^' operators are not supported.",
            )

        prev_non_ws = ""
        for ch in seg_text:
            if ch == "(":
                paren_depth += 1
                saw_parens = True
            elif ch == ")":
                if prev_non_ws == "(":
                    return ParsedFTSQuery(
                        raw_query=raw_query,
                        status=QueryStatus.MALFORMED_REJECTED,
                        error_reason="Empty parentheses '()' are not permitted in search query.",
                    )
                paren_depth -= 1
                saw_parens = True
                if paren_depth < 0:
                    return ParsedFTSQuery(
                        raw_query=raw_query,
                        status=QueryStatus.MALFORMED_REJECTED,
                        error_reason="Unbalanced parentheses in search query.",
                    )
            if not ch.isspace():
                prev_non_ws = ch

        normalised_unquoted = seg_text.replace("(", " ").replace(")", " ")
        for word in normalised_unquoted.split():
            if word in {"OR", "NOT"} or _UNSUPPORTED_NEAR_RE.match(word):
                return ParsedFTSQuery(
                    raw_query=raw_query,
                    status=QueryStatus.MALFORMED_REJECTED,
                    error_reason=(
                        "Unsupported FTS5 boolean or proximity operator (OR, NOT, NEAR); "
                        "supply positive search terms instead."
                    ),
                )
            if _FTS_COLUMN_FILTER_RE.match(word):
                return ParsedFTSQuery(
                    raw_query=raw_query,
                    status=QueryStatus.MALFORMED_REJECTED,
                    error_reason="FTS5 column-filter syntax ('column:term') is not permitted.",
                )
            if word == "AND":
                ordered_items.append(("AND", "AND"))
                continue
            if not any(ch.isalnum() for ch in word):
                warnings.append(f"Ignored standalone punctuation token: {word!r}.")
                continue

            tokens.append(word)
            ordered_items.append(("TERM", _quote_fts5_term(word)))

    if paren_depth != 0:
        return ParsedFTSQuery(
            raw_query=raw_query,
            status=QueryStatus.MALFORMED_REJECTED,
            error_reason="Unbalanced parentheses in search query.",
        )

    if saw_parens:
        warnings.append(
            "Grouping parentheses were normalised; all search terms remain strictly conjoined (AND)."
        )

    # Validate AND operator placement: never leading, trailing, or consecutive.
    match_terms: list[str] = []
    expecting_term = True
    saw_explicit_and = False
    for kind, val in ordered_items:
        if kind == "AND":
            if expecting_term:
                return ParsedFTSQuery(
                    raw_query=raw_query,
                    status=QueryStatus.MALFORMED_REJECTED,
                    error_reason="Malformed 'AND' operator placement in search query.",
                )
            saw_explicit_and = True
            expecting_term = True
        else:
            match_terms.append(val)
            expecting_term = False

    if saw_explicit_and and expecting_term:
        return ParsedFTSQuery(
            raw_query=raw_query,
            status=QueryStatus.MALFORMED_REJECTED,
            error_reason="Trailing 'AND' operator in search query requires a following term.",
        )
    if saw_explicit_and:
        warnings.append("Explicit 'AND' operator preserved as strict conjunction.")

    if not match_terms:
        return ParsedFTSQuery(
            raw_query=raw_query,
            status=QueryStatus.NO_SEARCHABLE_TOKENS,
            warnings=warnings,
            error_reason="Search query contains no searchable alphanumeric terms.",
        )

    if len(match_terms) > MAX_QUERY_TERMS:
        return ParsedFTSQuery(
            raw_query=raw_query,
            status=QueryStatus.MALFORMED_REJECTED,
            error_reason=f"Search query exceeds maximum of {MAX_QUERY_TERMS} searchable terms.",
        )

    return ParsedFTSQuery(
        raw_query=raw_query,
        status=QueryStatus.VALID,
        fts5_match_expr=" AND ".join(match_terms),
        tokens=tokens,
        phrases=phrases,
        warnings=warnings,
        error_reason=None,
    )
