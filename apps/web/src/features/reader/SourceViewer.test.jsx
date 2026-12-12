/** @vitest-environment jsdom */
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
const { requestMock } = vi.hoisted(() => ({ requestMock: vi.fn() }));
vi.mock("../../shared/api/client.js", () => ({ API: "http://localhost:8000", request: requestMock }));
// Indexed compatibility reader; original DOCX behavior has its own regression suite.
import { IndexedSourceViewer as SourceViewer } from "./SourceViewer.jsx";
import { clearQueryCache } from "../../shared/api/queryCache.js";

const props = { onFocus: vi.fn(), onClearFocus: vi.fn() };
const report = (format) => ({ id: format, sessionId: "chat", source_format: format, file_name: `report.${format}`, extraction_status: "ready" });
beforeEach(() => { window.dispatchEvent(new CustomEvent("sourcelens:identity-changed")); });
afterEach(() => { cleanup(); clearQueryCache(); requestMock.mockReset(); });

it.each(["markdown", "docx"])("opens %s paragraphs and tables, and reuses the source page when reopened", async (format) => {
  const origin = format === "docx" ? "docx_table_cell" : "md_table_cell";
  requestMock.mockResolvedValue({ source_regions: [
    { id: "p", kind: "paragraph", text: "Doanh thu quý 1", origins: [] },
    { id: "cell", kind: "table_cell", text: "120 tỷ", origins: [{ type: origin, table_index: 0, row: 1, column: 1 }] },
  ] });
  const first = render(<SourceViewer {...props} report={report(format)} />);
  await screen.findByText("120 tỷ");
  expect(screen.getByRole("table")).toBeTruthy();
  first.unmount();
  render(<SourceViewer {...props} report={report(format)} />);
  await screen.findByText("Doanh thu quý 1");
  expect(requestMock).toHaveBeenCalledTimes(1);
});

it("reuses an Excel window when returning to a sheet and preserves zero values", async () => {
  requestMock.mockImplementation(async (path) => path.includes("/source?") ? {
    manifest: { sheets: [{ name: "Q1", state: "visible" }, { name: "Q2", state: "visible" }] }, source_regions: [],
  } : { sheet_name: path.includes("Q2") ? "Q2" : "Q1", cell_range: "A1:P32", range: { column_start: 1, column_end: 1 }, cells: [
    { id: "zero", value: "0", origins: [{ type: "xlsx_cell", cell: "A1" }] },
  ] });
  render(<SourceViewer {...props} report={report("xlsx")} />);
  await screen.findByRole("button", { name: "A1: 0" });
  fireEvent.click(screen.getByRole("tab", { name: "Q2" }));
  await waitFor(() => expect(screen.getByRole("table").getAttribute("aria-label")).toContain("Q2"));
  fireEvent.click(screen.getByRole("tab", { name: "Q1" }));
  await waitFor(() => expect(screen.getByRole("table").getAttribute("aria-label")).toContain("Q1"));
  expect(requestMock.mock.calls.filter(([path]) => path.includes("/range?"))).toHaveLength(2);
});

it("clears source data on identity changes even while no viewer is mounted", async () => {
  requestMock.mockResolvedValue({ source_regions: [{ id: "p", kind: "paragraph", text: "Private", origins: [] }] });
  const first = render(<SourceViewer {...props} report={report("markdown")} />);
  await screen.findByText("Private"); first.unmount();
  window.dispatchEvent(new CustomEvent("sourcelens:identity-changed"));
  requestMock.mockResolvedValue({ source_regions: [] });
  render(<SourceViewer {...props} report={report("markdown")} />);
  await screen.findByText("Tài liệu chưa có nội dung văn bản có thể hiển thị.");
  expect(screen.queryByText("Private")).toBeNull();
});
