"""Unicode normalization for text extracted from official curriculum PDFs."""
from __future__ import annotations

import unicodedata


def normalize_official_text(value: str) -> str:
    """Normalize compatibility glyphs and Arabic variants in Persian source text."""
    normalized = unicodedata.normalize("NFKC", value)
    return normalized.replace("\u064a", "\u06cc").replace("\u0643", "\u06a9")
