/** @vitest-environment jsdom */
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
const { requestMock } = vi.hoisted(() => ({ requestMock: vi.fn() }));
vi.mock("../../shared/api/client.js", () => ({ API: "http://localhost:8000", request: requestMock }));
import { SourceViewer } from "./SourceViewer.jsx";
import { clearQueryCache } from "../../shared/api/queryCache.js";
const props = { report: { id: "doc", sessionId: "chat", version_id: "v1", source_format: "xlsx", file_name: "Mock.xlsx", extraction_status: "ready" }, onFocus: vi.fn(), onClearFocus: vi.fn() };
const citation = (sheet, cell, nonce = 1) => ({ source_region_id: `id-${cell}`, nonce, origins: [{ type: "xlsx_cell", sheet_name: sheet, cell }] });
const rangeCalls = () => requestMock.mock.calls.filter(([path]) => path.includes("/range?"));
const sheets = [{ name: "Q1", state: "visible" }, { name: "Q2", state: "visible" }, { name: "Hidden", state: "hidden" }];
function windowFor(path) {
  const url = new URL(path, "http://local"), cellRange = url.searchParams.get("cell_range");
  const sheet = decodeURIComponent(path.split("/sheets/")[1].split("/range")[0]);
  const cell = cellRange.split(":")[0];
  return { sheet_name: sheet, cell_range: cellRange, range: { column_start: 1, column_end: 1 }, cells: [{ id: `id-${cell}`, value: "42", origins: [{ type: "xlsx_cell", sheet_name: sheet, cell }] }] };
}
function api(read = async (path) => windowFor(path)) {
  requestMock.mockImplementation(async (path) => path.includes("/source?") ? { manifest: { sheets }, source_regions: [] } : read(path));
}
beforeEach(() => { window.dispatchEvent(new CustomEvent("sourcelens:identity-changed")); Element.prototype.scrollIntoView = vi.fn(); });
afterEach(() => { cleanup(); clearQueryCache(); requestMock.mockReset(); props.onFocus.mockClear(); props.onClearFocus.mockClear(); vi.restoreAllMocks(); });
it("does not switch to another sheet or request its range when a cited sheet is missing", async () => {
  api(); const mounted = render(<SourceViewer {...props} />); await screen.findByRole("table");
  const before = rangeCalls().length;
  mounted.rerender(<SourceViewer {...props} focus={citation("Deleted", "D100")} />);
  expect((await screen.findByRole("alert")).textContent).toContain("Trang tính được trích dẫn không còn trong tài liệu");
  expect(screen.getByRole("tab", { name: "Q1" }).getAttribute("aria-selected")).toBe("true");
  expect(rangeCalls()).toHaveLength(before);
});
it.each(["A0", "XFE10", "A1048577", "nonsense"])("rejects invalid citation address %s before issuing a range request", async (cell) => {
  api(); const mounted = render(<SourceViewer {...props} />); await screen.findByRole("table");
  const before = rangeCalls().length;
  mounted.rerender(<SourceViewer {...props} focus={citation("Q2", cell)} />);
  expect((await screen.findByRole("alert")).textContent).toContain("Địa chỉ ô được trích dẫn không hợp lệ");
  expect(rangeCalls()).toHaveLength(before);
});
it("clamps a citation window to Excel's final row and column", async () => {
  api(); const mounted = render(<SourceViewer {...props} />); await screen.findByRole("table");
  mounted.rerender(<SourceViewer {...props} focus={citation("Q2", "$XFD$1048576")} />);
  await waitFor(() => expect(rangeCalls().some(([path]) => path.includes("XEW1048565%3AXFD1048576"))).toBe(true));
  expect(rangeCalls().some(([path]) => path.includes("XFG"))).toBe(false);
});
it("opens a cited hidden sheet only after checking that it exists", async () => {
  api(); const mounted = render(<SourceViewer {...props} />); await screen.findByRole("table");
  mounted.rerender(<SourceViewer {...props} focus={citation("Hidden", "D100")} />);
  await screen.findByRole("table", { name: /Vùng Hidden!/ });
  expect(screen.getByRole("tab", { name: "Hidden · ẩn" }).getAttribute("aria-selected")).toBe("true");
});
it("retries a failed cited range and keeps the opened sheet during a temporary error", async () => {
  let fail = true; api(async (path) => { if (path.includes("/Q1/") && !path.includes("A1%3AP32") && fail) throw new Error("Offline"); return windowFor(path); });
  const mounted = render(<SourceViewer {...props} />); await screen.findByRole("table");
  mounted.rerender(<SourceViewer {...props} focus={citation("Q1", "D100")} />);
  await screen.findByRole("alert"); expect(screen.getByRole("table", { name: "Vùng Q1!A1:P32" })).toBeTruthy();
  fail = false; fireEvent.click(screen.getByRole("button", { name: "Thử mở vùng ô" }));
  expect(document.activeElement).toBe(screen.getByRole("region", { name: "Vùng ô đang xem" }));
  await screen.findByRole("table", { name: "Vùng Q1!A96:H107" });
  expect(rangeCalls().filter(([path]) => path.includes("A96%3AH107"))).toHaveLength(2);
});
it("rejects a citation explicitly bound to a different document version", async () => {
  api(); const mounted = render(<SourceViewer {...props} />); await screen.findByRole("table"); const before = rangeCalls().length;
  mounted.rerender(<SourceViewer {...props} focus={{ ...citation("Q2", "D100"), document_version_id: "old-version" }} />);
  expect((await screen.findByRole("alert")).textContent).toContain("phiên bản tài liệu khác");
  expect(rangeCalls()).toHaveLength(before);
});

it("highlights a merged anchor when a citation points to a covered cell, retaining the cited address", async () => {
  api(async (path) => ({ ...windowFor(path), merged_ranges: ["A1:C3"] }));
  const mounted = render(<SourceViewer {...props} />); await screen.findByRole("table");
  mounted.rerender(<SourceViewer {...props} focus={citation("Q1", "B2")} />);
  const anchor = screen.getByRole("button", { name: "A1: 42" }).closest("td");
  await waitFor(() => expect(anchor.classList.contains("focused")).toBe(true));
  expect(screen.getByText("Ô B2 thuộc vùng gộp A1:C3. Giá trị được lưu tại A1.")).toBeTruthy();
  expect(screen.getByText("Q1!B2")).toBeTruthy();
  await waitFor(() => expect(Element.prototype.scrollIntoView.mock.instances).toContain(anchor));
});
it("clips a huge merged region to the visible window and offers its original cell explicitly", async () => {
  api(async (path) => {
    const result = windowFor(path);
    if (result.cell_range !== "C100:D101") return result;
    return { ...result, range: { column_start: 3, column_end: 4 }, merged_ranges: ["A1:XFD1048576"], cells: ["C100", "D100", "C101", "D101"].map((cell) => ({ id: cell, value: null, origins: [{ type: "xlsx_cell", sheet_name: "Q1", cell }] })) };
  });
  render(<SourceViewer {...props} />); await screen.findByRole("table");
  fireEvent.change(screen.getByLabelText("Địa chỉ ô"), { target: { value: "C100:D101" } });
  fireEvent.click(screen.getByRole("button", { name: "Xem vùng" }));
  const button = await screen.findByRole("button", { name: "Mở ô gốc A1 của vùng gộp A1:XFD1048576" });
  expect(button.closest("td").rowSpan).toBe(2); expect(button.closest("td").colSpan).toBe(2);
  expect(document.querySelectorAll(".rd-xlsx-grid td")).toHaveLength(1);
  fireEvent.click(button);
  await screen.findByRole("table", { name: "Vùng Q1!A1:H12" });
  expect(props.onFocus).not.toHaveBeenCalled();
});
it("rejects a mismatched sheet response and retries without using that cached response", async () => {
  let wrong = true; api(async (path) => { const data = windowFor(path); return path.includes("/Q2/") && wrong ? { ...data, sheet_name: "Wrong" } : data; });
  const mounted = render(<SourceViewer {...props} />); await screen.findByRole("table");
  mounted.rerender(<SourceViewer {...props} focus={citation("Q2", "D100")} />);
  expect((await screen.findByRole("alert")).textContent).toContain("không thuộc trang tính đã chọn");
  expect(screen.queryByRole("table", { name: /Wrong/ })).toBeNull();
  wrong = false; fireEvent.click(screen.getByRole("button", { name: "Thử mở vùng ô" }));
  await screen.findByRole("table", { name: "Vùng Q2!A96:H107" });
  expect(rangeCalls().filter(([path]) => path.includes("/Q2/"))).toHaveLength(2);
});
