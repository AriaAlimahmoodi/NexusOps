"""Streaming XLSX reader that preserves workbook values and column names."""
from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any
from zipfile import BadZipFile, ZipFile

from openpyxl import load_workbook

from tools.adapters.base import MAX_SOURCE_BYTES, SourceSpec


MAX_XLSX_EXPANDED_BYTES = 2 * MAX_SOURCE_BYTES
MAX_XLSX_ARCHIVE_MEMBERS = 10_000
MAX_XLSX_MEMBER_RATIO = 1_000
MAX_XLSX_ROWS = 1_048_576
MAX_XLSX_COLUMNS = 16_384


def _validate_workbook_archive(source_path: Path) -> None:
    try:
        with ZipFile(source_path) as archive:
            members = archive.infolist()
            if len(members) > MAX_XLSX_ARCHIVE_MEMBERS:
                raise XLSXSourceError(
                    f"XLSX archive exceeds the {MAX_XLSX_ARCHIVE_MEMBERS}-member limit."
                )
            expanded = 0
            names = set()
            for member in members:
                expanded += member.file_size
                names.add(member.filename)
                compressed = max(member.compress_size, 1)
                if member.file_size > compressed * MAX_XLSX_MEMBER_RATIO:
                    raise XLSXSourceError(
                        "XLSX archive member exceeds the supported compression ratio."
                    )
            if expanded > MAX_XLSX_EXPANDED_BYTES:
                raise XLSXSourceError(
                    f"XLSX expanded content exceeds the {MAX_XLSX_EXPANDED_BYTES}-byte limit."
                )
            if not {"[Content_Types].xml", "xl/workbook.xml"} <= names:
                raise XLSXSourceError("ZIP input is not a valid XLSX workbook.")
    except BadZipFile:
        raise XLSXSourceError("XLSX archive is corrupted or truncated.") from None


class XLSXSourceError(ValueError):
    """Raised when a workbook sheet cannot be represented as raw records."""


def iter_xlsx_records(
    path: str | Path,
    *,
    sheet_name: str | None = None,
    sheet_index: int | None = None,
    header_row: int = 1,
    data_only: bool = True,
) -> Iterator[dict[str, Any]]:
    """Yield worksheet rows as dictionaries, without semantic conversion.

    Header names and cell values are preserved. Completely blank rows are
    skipped. Formula cells use cached values by default; no formulas are
    evaluated by this adapter.
    """
    source_path = Path(path)
    if not source_path.is_file():
        raise FileNotFoundError(f"XLSX source does not exist: {source_path}")
    _validate_workbook_archive(source_path)
    if sheet_name is not None and (
        not isinstance(sheet_name, str) or not sheet_name.strip()
    ):
        raise ValueError("sheet_name must be a non-empty string when supplied.")
    if sheet_index is not None and (
        type(sheet_index) is not int or sheet_index < 0
    ):
        raise ValueError("sheet_index must be a non-negative integer.")
    if sheet_name is not None and sheet_index is not None:
        raise ValueError("Use either sheet_name or sheet_index, not both.")
    if type(header_row) is not int or header_row < 1:
        raise ValueError("header_row must be a positive integer.")
    if type(data_only) is not bool:
        raise ValueError("data_only must be a boolean.")

    workbook = load_workbook(
        source_path, read_only=True, data_only=data_only
    )
    try:
        if not workbook.worksheets:
            raise XLSXSourceError("XLSX workbook has no worksheets.")
        if sheet_name is not None:
            if sheet_name not in workbook.sheetnames:
                raise XLSXSourceError(
                    f"Worksheet {sheet_name!r} is not present in the workbook."
                )
            worksheet = workbook[sheet_name]
        elif sheet_index is not None:
            if sheet_index >= len(workbook.worksheets):
                raise XLSXSourceError(
                    f"Worksheet index {sheet_index} is outside the workbook."
                )
            worksheet = workbook.worksheets[sheet_index]
        else:
            worksheet = workbook.worksheets[0]

        header_values = next(
            worksheet.iter_rows(
                min_row=header_row, max_row=header_row, values_only=True
            ),
            None,
        )
        if not header_values:
            raise XLSXSourceError("XLSX worksheet has no header row.")
        while header_values and header_values[-1] is None:
            header_values = header_values[:-1]
        raw_headers = list(header_values)
        if not raw_headers or any(
            not isinstance(header, str) or not header.strip()
            for header in raw_headers
        ):
            raise XLSXSourceError(
                "XLSX header row contains an empty or non-text column name."
            )
        headers = [header for header in raw_headers if isinstance(header, str)]
        if len(headers) > MAX_XLSX_COLUMNS:
            raise XLSXSourceError(f"XLSX sheet exceeds the {MAX_XLSX_COLUMNS}-column format limit.")
        if len(set(headers)) != len(headers):
            duplicates = sorted(
                {header for header in headers if isinstance(header, str) and headers.count(header) > 1}
            )
            raise XLSXSourceError(
                f"XLSX header row contains duplicate names: {duplicates}"
            )
        if "__nexusops_source_row_number__" in headers:
            raise XLSXSourceError(
                "XLSX header uses reserved name "
                "'__nexusops_source_row_number__'."
            )

        for row_number, values in enumerate(
            worksheet.iter_rows(
                min_row=header_row + 1, values_only=True
            ),
            start=header_row + 1,
        ):
            if row_number > MAX_XLSX_ROWS:
                raise XLSXSourceError(f"XLSX sheet exceeds the {MAX_XLSX_ROWS}-row format limit.")
            if all(value is None for value in values):
                continue
            if any(value is not None for value in values[len(headers):]):
                raise XLSXSourceError(
                    f"Worksheet row {row_number} has data beyond the header width."
                )
            record = {
                name: values[position] if position < len(values) else None
                for position, name in enumerate(headers)
            }
            record["__nexusops_source_row_number__"] = row_number
            yield record
    finally:
        workbook.close()


class XLSXSourceAdapter:
    """XLSX implementation of the universal source adapter contract."""

    format_name = "xlsx"
    _SUPPORTED_OPTIONS = frozenset({"sheet_name", "sheet_index", "header_row", "data_only"})

    def iter_records(self, source: SourceSpec) -> Iterator[dict[str, Any]]:
        if not isinstance(source, SourceSpec):
            raise TypeError("source must be a SourceSpec instance.")
        unknown = set(source.options) - self._SUPPORTED_OPTIONS
        if unknown:
            raise ValueError(
                f"Unsupported XLSX source option(s): {sorted(unknown)}."
            )
        return iter_xlsx_records(
            source.uri,
            sheet_name=source.options.get("sheet_name"),
            sheet_index=source.options.get("sheet_index"),
            header_row=source.options.get("header_row", 1),
            data_only=source.options.get("data_only", True),
        )
