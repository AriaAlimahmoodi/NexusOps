"""Unicode normalization for text extracted from official curriculum PDFs."""
from __future__ import annotations

import unicodedata


def normalize_official_text(value: str) -> str:
    """Normalize compatibility glyphs and Arabic variants in Persian source text."""
    normalized = unicodedata.normalize("NFKC", value)
    return normalized.replace("\u064a", "\u06cc").replace("\u0643", "\u06a9")


def normalize_search_key(value: str) -> str:
    """Create a stable keyword for matching normalized Persian course titles."""
    normalized = normalize_official_text(value)
    normalized = normalized.replace("\\u200c", "").replace("\\u200d", "")
    normalized = normalized.replace("\\u200e", "").replace("\\u200f", "")
    normalized = normalized.replace("\\u0640", "")
    return " ".join(normalized.casefold().split())
