import json
from pathlib import Path
from unittest.mock import Mock

import pytest

from report_qa.application.document_assistant import run_assistant
from report_qa.application.text_evidence import match_quote, quote_bbox, suggest_quote

PDF = Path(__file__).parents[1] / "fixtures/extraction/report.pdf"
PAGE = (
    "Báo cáo thử nghiệm xu hướng doanh thu. Biểu đồ đường thể hiện biến động của năm khu\n"
    "vực A đến E. Bảng dữ liệu chứa doanh thu, chi phí và tỷ lệ tăng trưởng; mọi con số đều là dữ\n"
    "liệu giả phục vụ đánh giá.\nHình 1. Doanh thu theo khu vực. Đọc năm giá trị A–E.\n"
)


def test_exact_quote_across_line_breaks_returns_document_text():
    match = match_quote(PAGE, "biểu đồ đường thể hiện biến động của năm khu vực A đến E.")
    assert match == {"quote": "Biểu đồ đường thể hiện biến động của năm khu vực A đến E.", "match": "exact"}


def test_dash_and_quote_styles_do_not_break_exact_match():
    match = match_quote(PAGE, "“Đọc năm giá trị A-E.”")
    assert match["quote"] == "Đọc năm giá trị A–E." and match["match"] == "exact"


def test_small_copy_error_snaps_to_the_real_sentence():
    match = match_quote(PAGE, "Biểu đồ đường thể hiện biến đông của năm khu vưc A đến E")
    assert match == {"quote": "Biểu đồ đường thể hiện biến động của năm khu vực A đến E.", "match": "snapped"}


FACTS = "Doanh thu thuần năm 2024 đạt 1.250 tỷ đồng, tăng 15% so với cùng kỳ. Lợi nhuận sau thuế giảm 8% so với năm trước."


@pytest.mark.parametrize("quote", [
    "Lợi nhuận sau thuế tăng 8% so với năm trước.",  # direction flipped
    "Doanh thu thuần năm 2024 đạt 2.250 tỷ đồng, tăng 15% so với cùng kỳ.",  # number changed
    "Lợi nhuận sau thuế giảm 18% so với năm trước.",
    "Lợi nhuận sau thuế không giảm 8% so với năm trước.",  # negation added
    "Biểu đồ đường thể hiện biến động của 5 khu vực A đến E",  # a digit is not the word it replaces
])
def test_a_snap_never_changes_a_number_or_a_polarity_word(quote):
    assert match_quote(FACTS + "\n" + PAGE, quote) is None


@pytest.mark.parametrize("quote", [
    "Lợi nhuận trước thuế năm 2023 đạt 1.250 tỷ đồng.",  # a word swapped: trước for sau
    "Chi phí thuần năm 2023 tăng 8% so với năm trước.",  # a subject swapped: Chi phí for Doanh thu
])
def test_a_quote_about_another_subject_does_not_snap(quote):
    page = "Lợi nhuận sau thuế năm 2023 đạt 1.250 tỷ đồng. Doanh thu thuần năm 2023 tăng 8% so với năm trước."
    assert match_quote(page, quote) is None


def test_spacing_and_punctuation_slips_snap():
    page = "Doanh thu thuần năm 2023 tăng 8% so với năm trước."
    assert match_quote(page, "Doanh thu thuần năm 2023 tăng 8 % so với năm trước")["quote"] == page


def test_copy_noise_around_unchanged_numbers_still_snaps():
    match = match_quote(FACTS, "Lợi nhuận sau thue giảm 8% so vói năm trước")
    assert match == {"quote": "Lợi nhuận sau thuế giảm 8% so với năm trước.", "match": "snapped"}


def test_paraphrase_or_invented_text_is_rejected_with_a_hint():
    assert match_quote(PAGE, "Lợi nhuận tăng mạnh trong năm 2024") is None
    assert match_quote(PAGE, "Q1") is None
    hint = suggest_quote(PAGE, "mọi số liệu đều là dữ liệu giả để phục vụ cho việc đánh giá")
    assert hint == "mọi con số đều là dữ liệu giả phục vụ đánh giá."


def test_quote_is_located_on_the_pdf_page():
    import pymupdf

    with pymupdf.open(PDF) as pdf:
        line = next(line for line in pdf[0].get_text().splitlines() if len(line.split()) >= 4)
    box = quote_bbox(PDF, 1, line)
    assert box is not None and 0 <= box[0] < box[2] <= 1 and 0 <= box[1] < box[3] <= 1
    assert quote_bbox(PDF, 1, "không có trong tài liệu này") is None
    assert quote_bbox(PDF, 99, line) is None



def test_repeated_quote_box_covers_only_the_first_occurrence(tmp_path):
    import pymupdf

    sentence = "Doanh thu tăng 15 phần trăm trong năm 2024."
    paragraph = "Doanh thu tăng mười lăm phần trăm trong năm hai nghìn không trăm hai mươi bốn ở mọi khu vực"
    path = tmp_path / "repeat.pdf"
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((50, 80), sentence, fontname="helv")
        page.insert_text((50, 760), sentence, fontname="helv")
        page.insert_textbox(pymupdf.Rect(50, 200, 250, 300), paragraph)
        page.insert_textbox(pymupdf.Rect(50, 500, 250, 600), paragraph)
        pdf.save(path)
    with pymupdf.open(path) as pdf:
        sentence, paragraph = (" ".join(pdf[0].get_textbox(rect).split()) for rect in
                               (pymupdf.Rect(40, 60, 560, 90), pymupdf.Rect(40, 190, 260, 310)))
    line = quote_bbox(path, 1, sentence)
    assert line[3] < 0.15
    box = quote_bbox(path, 1, paragraph)
    assert 0.2 < box[1] < box[3] < 0.45

def context():
    return {
        "pages": [{"page": 1, "text": PAGE}],
        "evidences": [{"evidence_key": "a", "page_number": 1, "numeric_value": "26", "data_status": "valid"}],
        "chart_regions": [],
    }


def sequence(*actions):
    return Mock(side_effect=[json.dumps(a) for a in actions])


def test_explanation_needs_a_verbatim_quote_and_gets_a_hint_on_retry():
    complete = sequence(
        {"action": "answer", "answer": "Số liệu là giả lập.",
         "sources": [{"page": 1, "quote": "mọi số liệu đều là dữ liệu giả để phục vụ cho việc đánh giá"}]},
        {"action": "answer", "answer": "Số liệu là giả lập.",
         "sources": [{"page": 1, "quote": "mọi con số đều là dữ liệu giả phục vụ đánh giá."}]},
    )
    result = run_assistant("Số liệu có thật không?", context(), complete=complete, read_chart=Mock())
    feedback = json.loads(complete.call_args.args[1])["tool_results"][0]
    assert feedback["rejected_sources"][0]["closest_text_on_page"] == "mọi con số đều là dữ liệu giả phục vụ đánh giá."
    assert result["sources"] == [{"page": 1, "quote": "mọi con số đều là dữ liệu giả phục vụ đánh giá.", "match": "exact"}]


def test_bad_extra_quote_is_dropped_when_data_citations_ground_the_answer():
    complete = sequence({
        "action": "answer", "answer": "Vùng B là 26.", "evidence_keys": ["a"],
        "sources": [{"page": 1, "quote": "Vùng B dẫn đầu"}, {"page": 7, "quote": "Hình 1."}],
    })
    result = run_assistant("B?", context(), complete=complete, read_chart=Mock())
    assert result["evidence_keys"] == ["a"] and result["sources"] == []
    assert result["trace"][-1] == {"stage": "citation_validation", "status": "omitted_unsupported_quotes", "count": 2}


def test_flow_returns_located_text_and_data_evidence(tmp_path, monkeypatch):
    from report_qa.api import document_assistant_flow as flow
    from report_qa.api.main import extraction_with_evidence_revisions, snapshot_answer_revision

    repo = Path(__file__).resolve().parents[4]
    base = json.loads((repo / "examples/tien-extraction/output/document.json").read_text(encoding="utf-8"))
    path = tmp_path / "base.json"
    path.write_text(json.dumps(base))
    monkeypatch.setattr(flow, "extraction_path", lambda name: path)
    monkeypatch.setattr(flow, "document_path", lambda name: repo / "examples/tien-extraction/report.pdf")
    monkeypatch.setattr(flow, "save_catalog", Mock())
    quote = "Báo cáo thử nghiệm doanh thu năm 2024."
    key = base["evidence_batch"]["evidences"][0]["evidence_key"]
    session = {"messages": []}
    message = flow.answer_document(
        session, {"id": "doc", "extraction_name": "x", "storage_name": "x", "extraction_status": "ready",
                  "extraction_run_id": base["evidence_batch"]["extraction_run_id"]}, "?", "trace", [], {"sessions": {}},
        overlay=lambda document, extraction: extraction_with_evidence_revisions(document, extraction, base), snapshot=snapshot_answer_revision,
        complete=sequence({"action": "answer", "answer": "Báo cáo doanh thu 2024; Q1 là 1250.50.",
                           "evidence_keys": [key], "sources": [{"page": 1, "quote": quote}]}),
    )["assistant_message"]
    text, data = message["structured_answer"]["evidence"]
    assert text["kind"] == "text" and text["quote"] == quote and text["bbox"] is not None
    assert data["kind"] == "data" and data["label"] == "Q1 · Doanh thu" and data["value"] == "1250.50"
    assert message["citations"] == message["structured_answer"]["evidence"]



def test_quote_boxes_preserve_line_fragments_and_rotation_without_unrelated_tail(tmp_path):
    import pymupdf
    from report_qa.application.text_evidence import quote_boxes
    path = tmp_path / "fragments.pdf"
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=400, height=600)
        page.insert_text((40, 100), "Revenue increased")
        page.insert_text((40, 115), "by 25 percent.")
        page.insert_text((250, 450), "unrelated ending")
        page.set_rotation(90)
        pdf.save(path)
    boxes = quote_boxes(path, 1, "Revenue increased by 25 percent.")
    assert len(boxes) == 2
    assert all(0 <= b[0] < b[2] <= 1 and 0 <= b[1] < b[3] <= 1 for b in boxes)
    assert all(b[0] > .75 and b[3] < .4 for b in boxes)
    assert quote_boxes(path, 1, "Revenue increased by 25 percent. invented words unrelated ending") == []


def test_unicode_fallback_repairs_only_ephemeral_context_and_uses_stat_cache(tmp_path, monkeypatch):
    from copy import deepcopy
    from report_qa.application import pdf_source_text as decoder
    path = tmp_path / "source.pdf"
    path.write_bytes(b"original")
    pages = [{"page": 1, "text": "Doanh thu t\x03 ng"}, {"page": 2, "text": "Số liệu gốc 0"}]
    before = deepcopy(pages)
    read = Mock(return_value="Doanh thu tăng")
    monkeypatch.setattr(decoder, "_read_page", read)
    fixed, trace = decoder.repair_pdf_pages(path, pages)
    assert fixed[0]["text"] == "Doanh thu tăng" and pages == before
    assert fixed[1] is pages[1] and trace["repaired_pages"] == [1]
    read.assert_called_once()
    read.return_value = "Lỗi\x03 khác"
    assert decoder.repair_pdf_pages(path, pages)[0] == pages


def test_pdfium_fallback_locates_first_match_in_pdf_coordinates(tmp_path):
    import pymupdf
    from report_qa.application.pdf_source_text import pdfium_quote_rects, _read_page
    path = tmp_path / "decoder.pdf"
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=400, height=600)
        page.insert_text((40, 100), "Revenue 507%")
        page.insert_text((40, 400), "Revenue 507%")
        pdf.save(path)
    rects = pdfium_quote_rects(path, 1, "507%")
    assert len(rects) == 1 and rects[0][1] > 490
    stat = path.stat()
    assert _read_page(str(path), stat.st_mtime_ns, stat.st_size, 1).count("507%") == 2
    assert pdfium_quote_rects(path, 1, "not in source") == []
