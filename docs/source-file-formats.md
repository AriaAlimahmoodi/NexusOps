# Supported source file formats

NexusOps' default raw-source registry supports CSV, JSON, HTTP API sources,
configured API sources, XLSX workbooks, and PDF documents.

Adapters only read raw records. They do not decide which columns mean
canonical fields, infer skills from prose, or publish records. The existing
mapping and validation steps must still be configured for each dataset.

## XLSX

The XLSX adapter reads one worksheet at a time and streams records from the
selected sheet. By default, it reads the first sheet, uses row 1 as headers,
and returns cached formula values where the workbook contains them. It does
not calculate formulas. The source row number is included as
`__nexusops_source_row_number__` for traceability.

```python
SourceSpec(
    "IranITJobs2021.xlsx",
    options={"sheet_name": "Sheet1", "header_row": 1},
)
```

Use `sheet_index` instead of `sheet_name` to select a zero-based sheet
position. Empty or duplicate headers and data beyond the header width are
rejected.

## PDF

The PDF adapter yields one record per page with a one-based `pdf_page` and
the page's extracted `text`. Page limits can be selected with
`first_page` and `last_page`. PDFs without an embedded text layer require
OCR; OCR is not performed by this adapter.

```python
SourceSpec(
    "Iran_BSc_Computer_Engineering_Curriculum_1403.pdf",
    options={"first_page": 1, "last_page": 10},
)
```

Extracted text remains raw source evidence. Course names, credits, categories,
and skills must be mapped and reviewed before being published into the
curriculum dataset.
