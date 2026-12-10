from datetime import date
from uuid import uuid4

from openpyxl import Workbook

from report_qa.application.native_document import read_xlsx_range


def test_xlsx_range_supports_sparse_empty_merged_zero_formula_and_date_cells(tmp_path):
    path = tmp_path / "sparse.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Q1"
    sheet.merge_cells("A1:B1")
    sheet["A1"] = "Doanh thu"
    sheet["C2"] = 0
    sheet["D3"] = "=1+2"
    sheet["A4"] = date(2026, 1, 2)
    workbook.save(path)
    workbook.close()

    result = read_xlsx_range(path, str(uuid4()), "Q1", "A1:D4")
    cells = {cell["label"]: cell for cell in result["cells"]}

    assert cells["Q1!A1"]["value"] == "Doanh thu"
    assert cells["Q1!B1"]["value_status"] == "empty"
    assert cells["Q1!B1"]["merge_range"] == "A1:B1"
    assert cells["Q1!B1"]["merge_anchor"] == "A1"
    assert cells["Q1!C2"]["value"] == "0"
    assert cells["Q1!C2"]["value_status"] == "valid"
    assert cells["Q1!D3"]["formula"] == "=1+2"
    assert cells["Q1!D3"]["value_status"] == "missing_cache"
    assert cells["Q1!A4"]["value"] == "2026-01-02T00:00:00"
    assert cells["Q1!A4"]["value_kind"] == "date"
    assert len(result["cells"]) == 16


def test_xlsx_rejects_a_range_beyond_the_read_budget(tmp_path):
    import pytest

    from report_qa.application.file_formats import FileFormatError

    path = tmp_path / "small.xlsx"
    workbook = Workbook()
    workbook.save(path)
    workbook.close()

    with pytest.raises(FileFormatError, match="XLSX_RANGE_LIMIT"):
        read_xlsx_range(path, str(uuid4()), "Sheet", "A1:Q65")


def test_xlsx_workbooks_close_when_processing_fails_after_open(tmp_path, monkeypatch):
    import openpyxl
    import pytest

    from report_qa.application.file_formats import FileFormatError

    path = tmp_path / "valid.xlsx"
    workbook = Workbook()
    workbook.save(path)
    workbook.close()
    opened = []

    class TrackedWorkbook:
        sheetnames = []

        def __init__(self):
            self.closed = False
            opened.append(self)

        def close(self):
            self.closed = True

    monkeypatch.setattr(openpyxl, "load_workbook", lambda *_args, **_kwargs: TrackedWorkbook())

    with pytest.raises(FileFormatError, match="XLSX_SHEET_NOT_FOUND"):
        read_xlsx_range(path, str(uuid4()), "Sheet", "A1:A1")

    assert len(opened) == 2
    assert all(item.closed for item in opened)
