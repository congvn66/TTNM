"""Authoritative allowlist and server-side validation for uploaded documents.

The browser's filename and Content-Type are hints only. Every accepted file is
sniffed and parsed by its format adapter before it is published in the catalog.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any
import zipfile


MAX_DOCUMENT_BYTES = 100 * 1024 * 1024
MAX_PDF_PAGES = 500
MAX_XLSX_CELLS = 200_000
MAX_XLSX_SHEETS = 200


@dataclass(frozen=True, slots=True)
class FileFormat:
    key: str
    extensions: tuple[str, ...]
    content_types: tuple[str, ...]
    viewer: str
    label: str

    @property
    def canonical_content_type(self) -> str:
        return self.content_types[0]


FORMATS: dict[str, FileFormat] = {
    "pdf": FileFormat("pdf", (".pdf",), ("application/pdf",), "pdf", "PDF"),
    "markdown": FileFormat("markdown", (".md", ".markdown"), ("text/markdown", "text/x-markdown", "text/plain"), "markdown", "Markdown"),
    "docx": FileFormat("docx", (".docx",), ("application/vnd.openxmlformats-officedocument.wordprocessingml.document",), "docx", "Word"),
    "xlsx": FileFormat("xlsx", (".xlsx",), ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",), "xlsx", "Excel"),
}
BY_EXTENSION = {extension: spec for spec in FORMATS.values() for extension in spec.extensions}
GENERIC_CONTENT_TYPES = {"", "application/octet-stream", "binary/octet-stream"}


class FileFormatError(ValueError):
    def __init__(self, code: str, message: str | None = None) -> None:
        super().__init__(message or code)
        self.code = code


def format_from_name(file_name: str) -> FileFormat:
    extension = Path(file_name).suffix.casefold()
    result = BY_EXTENSION.get(extension)
    if result is None:
        raise FileFormatError("UNSUPPORTED_FILE_TYPE")
    return result


def normalize_content_type(value: str | None) -> str:
    return str(value or "").split(";", 1)[0].strip().casefold()


def verify_declared_format(file_name: str, declared_content_type: str | None) -> FileFormat:
    """Reject an extension/MIME mismatch without trusting MIME as file proof."""
    spec = format_from_name(file_name)
    declared = normalize_content_type(declared_content_type)
    if declared not in GENERIC_CONTENT_TYPES and declared not in spec.content_types:
        raise FileFormatError("FILE_TYPE_MISMATCH")
    return spec


def _verify_ooxml(path: Path, *, main_part: str) -> None:
    try:
        with zipfile.ZipFile(path) as archive:
            names = set(archive.namelist())
            if "[Content_Types].xml" not in names or main_part not in names:
                raise FileFormatError("INVALID_OFFICE_DOCUMENT")
            members = archive.infolist()
            total = sum(item.file_size for item in members)
            if total > 512 * 1024 * 1024:
                raise FileFormatError("DOCUMENT_EXPANSION_LIMIT")
            if any(item.file_size > 32 * 1024 * 1024 and item.compress_size == 0 for item in members):
                raise FileFormatError("DOCUMENT_EXPANSION_LIMIT")
            if any(item.compress_size and item.file_size / item.compress_size > 500 for item in members):
                raise FileFormatError("DOCUMENT_EXPANSION_LIMIT")
    except zipfile.BadZipFile as exc:
        raise FileFormatError("INVALID_OFFICE_DOCUMENT") from exc


def inspect_document(path: Path, file_name: str, declared_content_type: str | None = None) -> dict[str, Any]:
    """Validate the actual bytes and return only safe, format-neutral metadata."""
    size = path.stat().st_size
    if size <= 0:
        raise FileFormatError("EMPTY_DOCUMENT")
    if size > MAX_DOCUMENT_BYTES:
        raise FileFormatError("DOCUMENT_TOO_LARGE")
    spec = verify_declared_format(file_name, declared_content_type)
    result: dict[str, Any] = {
        "source_format": spec.key,
        "content_type": spec.canonical_content_type,
        "viewer": spec.viewer,
        "page_count": None,
        "manifest": {},
    }
    if spec.key == "pdf":
        with path.open("rb") as stream:
            if not stream.read(5).startswith(b"%PDF-"):
                raise FileFormatError("INVALID_PDF")
        try:
            from pypdf import PdfReader

            reader = PdfReader(str(path), strict=False)
            if reader.is_encrypted:
                raise FileFormatError("PDF_ENCRYPTED")
            page_count = len(reader.pages)
        except FileFormatError:
            raise
        except Exception as exc:
            raise FileFormatError("INVALID_PDF") from exc
        if page_count <= 0:
            raise FileFormatError("EMPTY_PDF")
        if page_count > MAX_PDF_PAGES:
            raise FileFormatError("PDF_TOO_MANY_PAGES")
        result["page_count"] = page_count
        result["manifest"] = {"page_count": page_count}
    elif spec.key == "markdown":
        try:
            text = path.read_text(encoding="utf-8-sig")
        except UnicodeDecodeError as exc:
            raise FileFormatError("MARKDOWN_NOT_UTF8") from exc
        if "\x00" in text:
            raise FileFormatError("MARKDOWN_BINARY_CONTENT")
        result["manifest"] = {"encoding": "utf-8", "characters": len(text)}
    elif spec.key == "docx":
        _verify_ooxml(path, main_part="word/document.xml")
        try:
            from docx import Document as WordDocument

            document = WordDocument(path)
            block_count = len(document.paragraphs) + sum(len(table.rows) for table in document.tables)
        except Exception as exc:
            raise FileFormatError("INVALID_DOCX") from exc
        if block_count > 100_000:
            raise FileFormatError("DOCUMENT_BLOCK_LIMIT")
        result["manifest"] = {"block_count": block_count, "table_count": len(document.tables)}
    elif spec.key == "xlsx":
        _verify_ooxml(path, main_part="xl/workbook.xml")
        try:
            from openpyxl import load_workbook

            workbook = load_workbook(path, read_only=True, data_only=False, keep_links=False)
            if len(workbook.sheetnames) > MAX_XLSX_SHEETS:
                raise FileFormatError("XLSX_SHEET_LIMIT")
            sheets = [{"name": sheet.title, "state": sheet.sheet_state, "max_row": max(0, int(sheet.max_row or 0)), "max_column": max(0, int(sheet.max_column or 0))}
                      for sheet in workbook.worksheets]
            workbook.close()
        except FileFormatError:
            raise
        except Exception as exc:
            raise FileFormatError("INVALID_XLSX") from exc
        # max_row/max_column may be inflated by formatting; this is a cheap
        # structural ceiling, not a claim about populated cells.
        if sum(max(0, item["max_row"]) * max(0, item["max_column"]) for item in sheets) > MAX_XLSX_CELLS * 20:
            raise FileFormatError("XLSX_DIMENSION_LIMIT")
        result["manifest"] = {"sheets": sheets, "sheet_count": len(sheets)}
    return result


__all__ = [
    "BY_EXTENSION", "FORMATS", "MAX_DOCUMENT_BYTES", "MAX_PDF_PAGES", "MAX_XLSX_CELLS",
    "FileFormat", "FileFormatError", "format_from_name", "inspect_document", "normalize_content_type",
    "verify_declared_format",
]
