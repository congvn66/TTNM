from uuid import uuid4

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from report_qa.application.native_document import read_xlsx_range


def test_original_styles_and_dimensions_are_separate_from_source_values(tmp_path):
    path = tmp_path / "original.xlsx"
    book = Workbook()
    sheet = book.active
    sheet.title = "Quý 1"
    sheet["A1"] = "Doanh thu"
    sheet["A1"].font = Font(
        name="Times New Roman", size=18, bold=True, italic=True, color="FFFFFF"
    )
    sheet["A1"].fill = PatternFill("solid", fgColor="1E40AF")
    sheet["A1"].alignment = Alignment(
        horizontal="center", vertical="center", wrap_text=True
    )
    sheet["A1"].border = Border(bottom=Side(style="double", color="FF0000"))
    sheet.merge_cells("A1:C1")
    sheet.row_dimensions[1].height = 32
    sheet.column_dimensions["A"].width = 27
    sheet["B2"] = 0
    sheet["B2"].number_format = "#,##0.00"
    book.save(path)
    result = read_xlsx_range(path, str(uuid4()), "Quý 1", "A1:D4")
    presentation = result["presentation"]
    style = presentation["styles"][presentation["cell_styles"]["A1"]]
    assert style["font"]["name"] == "Times New Roman"
    assert style["font"]["size_pt"] == 18
    assert style["font"]["bold"] and style["font"]["italic"]
    assert style["font"]["color"] == "#FFFFFF"
    assert style["fill"] == "#1E40AF"
    assert style["alignment"]["horizontal"] == "center"
    assert style["borders"]["bottom"] == {"style": "double", "color": "#FF0000"}
    assert presentation["columns"]["1"]["width"] == 27
    assert presentation["rows"]["1"]["height_pt"] == 32
    zero = next(cell for cell in result["cells"] if cell["label"] == "Quý 1!B2")
    assert zero["raw_value"] == "0" and zero["value"] == "0"
    assert "style_id" not in zero and "style" not in zero
    assert result["merged_ranges"] == ["A1:C1"]


def test_presentation_is_bounded_to_the_requested_window(tmp_path):
    path = tmp_path / "range.xlsx"
    book = Workbook()
    sheet = book.active
    sheet["A1"] = "Không yêu cầu"
    sheet["E20"] = "Nguồn đang xem"
    sheet.column_dimensions["A"].width = 55
    sheet.column_dimensions["E"].width = 22
    sheet.row_dimensions[1].height = 60
    sheet.row_dimensions[20].height = 35
    book.save(path)
    result = read_xlsx_range(path, str(uuid4()), "Sheet", "D19:F21")
    assert set(result["presentation"]["cell_styles"]) == {
        f"{col}{row}" for col in "DEF" for row in (19, 20, 21)
    }
    assert "1" not in result["presentation"]["columns"]
    assert "1" not in result["presentation"]["rows"]
    assert result["presentation"]["rows"]["20"]["height_pt"] == 35


def test_nonfinite_workbook_dimensions_do_not_break_json_response(tmp_path):
    import json
    from zipfile import ZipFile

    path = tmp_path / "dimensions.xlsx"
    book = Workbook()
    sheet = book.active
    sheet["A1"] = 0
    sheet.column_dimensions["A"].width = 22
    sheet.row_dimensions[1].height = 32
    book.save(path)
    with ZipFile(path) as archive:
        members = {
            item.filename: archive.read(item.filename) for item in archive.infolist()
        }
    name = "xl/worksheets/sheet1.xml"
    members[name] = (
        members[name]
        .replace(b'width="22"', b'width="inf"')
        .replace(b'ht="32"', b'ht="nan"')
    )
    with ZipFile(path, "w") as archive:
        for name, content in members.items():
            archive.writestr(name, content)
    result = read_xlsx_range(path, str(uuid4()), "Sheet", "A1:B2")
    json.dumps(result, allow_nan=False)
    assert result["presentation"]["columns"]["1"]["width"] == 8.43
    assert result["presentation"]["rows"]["1"]["height_pt"] == 15
    assert result["cells"][0]["raw_value"] == "0"
