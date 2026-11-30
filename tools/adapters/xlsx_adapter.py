"""Streaming XLSX reader that preserves workbook values and column names."""
from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

from openpyxl import load_workbook

from tools.adapters.base import SourceSpec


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
        headers = list(header_values)
        if not headers or any(
            not isinstance(header, str) or not header.strip()
            for header in headers
        ):
            raise XLSXSourceError(
                "XLSX header row contains an empty or non-text column name."
            )
        if len(set(headers)) != len(headers):
            duplicates = sorted(
                {header for header in headers if headers.count(header) > 1}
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
    _SUPPORTED_OPTIONS = frozenset({
        "sheet_name", "sheet_index", "header_row", "data_only"
    })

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
