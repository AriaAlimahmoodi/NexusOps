"""Page-level PDF text reader; semantic extraction remains mapping-specific."""
from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

from pypdf import PdfReader

from tools.adapters.base import MAX_RECORD_BYTES, SourceSpec


MAX_PDF_PAGES = 10_000
MAX_PDF_PAGE_TEXT_BYTES = MAX_RECORD_BYTES


class PDFSourceError(ValueError):
    """Raised when a PDF cannot be read as page-level text records."""


def iter_pdf_records(
    path: str | Path,
    *,
    first_page: int = 1,
    last_page: int | None = None,
    strict_text: bool = False,
    max_pages: int = MAX_PDF_PAGES,
    max_page_text_bytes: int = MAX_PDF_PAGE_TEXT_BYTES,
) -> Iterator[dict[str, Any]]:
    """Yield one raw text record per selected PDF page.

    Page numbers are one-based. Image-only pages may produce empty text; OCR
    is outside this adapter's scope. No course, skill, or other entities are
    inferred from extracted prose.
    """
    source_path = Path(path)
    if not source_path.is_file():
        raise FileNotFoundError(f"PDF source does not exist: {source_path}")
    if type(first_page) is not int or first_page < 1:
        raise ValueError("first_page must be a positive integer.")
    if last_page is not None and (
        type(last_page) is not int or last_page < first_page
    ):
        raise ValueError("last_page must be >= first_page when supplied.")
    if type(strict_text) is not bool:
        raise ValueError("strict_text must be a boolean.")
    if type(max_pages) is not int or not 1 <= max_pages <= MAX_PDF_PAGES:
        raise ValueError(f"max_pages must be between 1 and {MAX_PDF_PAGES}.")
    if (type(max_page_text_bytes) is not int
            or not 1 <= max_page_text_bytes <= MAX_PDF_PAGE_TEXT_BYTES):
        raise ValueError(f"max_page_text_bytes must be between 1 and {MAX_PDF_PAGE_TEXT_BYTES}.")

    reader = PdfReader(str(source_path))
    if reader.is_encrypted:
        raise PDFSourceError("Encrypted PDF files are not supported.")
    page_count = len(reader.pages)
    if page_count > max_pages:
        raise PDFSourceError(f"PDF exceeds the configured {max_pages}-page extraction limit.")
    end_page = page_count if last_page is None else min(last_page, page_count)
    if first_page > page_count:
        raise PDFSourceError(
            f"first_page {first_page} is beyond the {page_count}-page document."
        )

    for page_number in range(first_page, end_page + 1):
        extracted_bytes = 0

        def count_text(text_fragment, _cm, _tm, _font, _font_size):
            nonlocal extracted_bytes
            extracted_bytes += len(text_fragment.encode("utf-8"))
            if extracted_bytes > max_page_text_bytes:
                raise PDFSourceError(
                    f"PDF page {page_number} exceeds the {max_page_text_bytes}-byte text limit."
                )

        try:
            text = reader.pages[page_number - 1].extract_text(visitor_text=count_text) or ""
        except PDFSourceError:
            raise
        except Exception as exc:
            raise PDFSourceError(
                f"PDF page {page_number} could not be safely extracted ({type(exc).__name__})."
            ) from None
        if strict_text and not text.strip():
            raise PDFSourceError(
                f"PDF page {page_number} has no extractable text; OCR may be required."
            )
        yield {"pdf_page": page_number, "text": text}


class PDFSourceAdapter:
    """PDF implementation of the universal source adapter contract."""

    format_name = "pdf"
    _SUPPORTED_OPTIONS = frozenset({"first_page", "last_page", "strict_text", "max_pages", "max_page_text_bytes"})

    def iter_records(self, source: SourceSpec) -> Iterator[dict[str, Any]]:
        if not isinstance(source, SourceSpec):
            raise TypeError("source must be a SourceSpec instance.")
        unknown = set(source.options) - self._SUPPORTED_OPTIONS
        if unknown:
            raise ValueError(
                f"Unsupported PDF source option(s): {sorted(unknown)}."
            )
        return iter_pdf_records(
            source.uri,
            first_page=source.options.get("first_page", 1),
            last_page=source.options.get("last_page"),
            strict_text=source.options.get("strict_text", False),
            max_pages=source.options.get("max_pages", MAX_PDF_PAGES),
            max_page_text_bytes=source.options.get("max_page_text_bytes", MAX_PDF_PAGE_TEXT_BYTES),
        )
