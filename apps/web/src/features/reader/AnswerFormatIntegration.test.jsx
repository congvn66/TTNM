// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { AnswerCard } from "./Notes.jsx";

afterEach(cleanup);

const box = [0.1, 0.2, 0.3, 0.25];
const noteFor = (text, evidence) => ({ id: "format", question: { body: "So sánh số liệu?" }, reply: { status: "completed", body: text, structured_answer: { answer: text, evidence, formulas: [], warnings: [] } } });

describe("formatted answer in the real chat card", () => {
  it("renders a table and preserves clickable sourced numbers while API paths stay literal code", () => {
    const onFocus = vi.fn();
    const text = "Kết quả trong báo cáo.\n\n| Mục | Giá trị |\n|---|---:|\n| Doanh thu | 125 |\n| API | `GET /api/v1/items` |";
    render(<AnswerCard note={noteFor(text, [{ kind: "data", evidence_key: "revenue", value: "125", raw_text: "125", label: "Doanh thu", page: 1, bbox: box, data_status: "valid" }])} onFocus={onFocus} onAsk={vi.fn()} onEdit={vi.fn()} />);
    const table = screen.getByRole("table");
    const number = within(table).getByRole("button", { name: /125/ });
    fireEvent.click(number);
    expect(onFocus).toHaveBeenCalledWith(expect.objectContaining({ key: "revenue" }));
    const route = within(table).getByText("GET /api/v1/items");
    expect(route.tagName).toBe("CODE");
    expect(route.querySelector("button")).toBeNull();
    expect(screen.getByRole("region", { name: "Bảng trong câu trả lời" }).tabIndex).toBe(0);
  });

  it("focuses separate PDF fragments and makes broken historical quotes readable without rewriting history", () => {
    const onFocus = vi.fn(), boxes = [box, [0.4, 0.2, 0.5, 0.25]];
    const quote = "Chữ nguồn\u0003 lỗi";
    const note = noteFor("Bản tóm tắt.", [{ kind: "text", page: 3, quote, boxes, bbox: [0.1, 0.2, 0.5, 0.25] }]);
    render(<AnswerCard note={note} onFocus={onFocus} onAsk={vi.fn()} onEdit={vi.fn()} />);
    fireEvent.click(screen.getByText("Phần chữ trích xuất chưa rõ. Bấm để xem bản gốc."));
    expect(onFocus).toHaveBeenCalledWith(expect.objectContaining({ boxes, page: 3, quote }));
    expect(note.reply.structured_answer.evidence[0].quote).toBe(quote);
  });
});
