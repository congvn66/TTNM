/** @vitest-environment jsdom */
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
const { requestMock } = vi.hoisted(() => ({ requestMock: vi.fn() }));
vi.mock("../../shared/api/client.js", () => ({ API: "http://localhost:8000", request: requestMock }));
// Indexed compatibility reader; original DOCX behavior has its own regression suite.
import { IndexedSourceViewer as SourceViewer } from "./SourceViewer.jsx";
import { clearQueryCache } from "../../shared/api/queryCache.js";
import { readerMemory, clearReaderMemory } from "./readerMemory.js";
const report = (format) => ({ id: format, sessionId: "chat", version_id: "v1", source_format: format, file_name: `report.${format}`, extraction_status: "ready" });
const props = { onFocus: vi.fn(), onClearFocus: vi.fn() };
beforeEach(() => {
  window.dispatchEvent(new CustomEvent("sourcelens:identity-changed"));
  Element.prototype.scrollIntoView = vi.fn();
  vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(600);
  vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockReturnValue(300);
  vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(function () {
    const source = this.dataset.sourceRegion;
    const parent = this.closest(".rd-native-scroll");
    const top = source?.startsWith("p") ? Number(source.slice(1)) * 40 - (parent?.scrollTop ?? 0) : 0;
    return { top, bottom: top + 40, left: 0, width: 600, height: 40 };
  });
});
afterEach(() => { cleanup(); clearQueryCache(); clearReaderMemory(); requestMock.mockReset(); vi.restoreAllMocks(); });
const page = (offset) => ({ next_offset: offset + 40 < 120 ? offset + 40 : null, source_regions: Array.from({ length: 40 }, (_, i) => ({ id: `p${offset + i}`, kind: "paragraph", text: `Paragraph ${offset + i}`, origins: [] })) });
it.each(["markdown", "docx"])("reopens %s at an anchor beyond the initial source page without loading the whole document", async (format) => {
  const doc = report(format), memory = readerMemory("a", doc);
  memory.patch({ nativeText: { representation: `chat:${format}:v1:`, anchorId: "p70", sourceOffset: 70, offset: -20 } });
  requestMock.mockImplementation(async (path) => page(Number(new URL(path, "http://local").searchParams.get("offset"))));
  const mounted = render(<SourceViewer {...props} report={doc} memory={memory} />);
  await screen.findByText("Paragraph 70");
  // Source text can paint before the lazy Markdown formatter settles. Wait
  // for its ready state before checking the restored final layout.
  await waitFor(() => expect(document.querySelector(".rd-native-scroll").getAttribute("aria-busy")).toBe("false"), { timeout: 5000 });
  expect(document.querySelector(".rd-native-scroll").scrollTop).toBe(2820);
  expect(requestMock.mock.calls.map(([path]) => new URL(path, "http://local").searchParams.get("offset"))).toEqual(["0", "57"]);
  expect(screen.getByText(/Đã lược qua 17 đoạn nguồn/)).toBeTruthy();
  mounted.unmount(); expect(memory.read().nativeText).toMatchObject({ anchorId: "p70", sourceOffset: 70, offset: -20 });
});
it("keeps the initial text page readable and explains a failed position restoration", async () => {
  const doc = report("markdown"), memory = readerMemory("a", doc);
  memory.patch({ nativeText: { representation: "chat:markdown:v1:", anchorId: "p70", sourceOffset: 70, offset: 0 } });
  requestMock.mockImplementation(async (path) => { if (!path.includes("offset=0&")) throw new Error("Offline"); return page(0); });
  render(<SourceViewer {...props} report={doc} memory={memory} />);
  await screen.findByText("Paragraph 0");
  expect((await screen.findByRole("status")).textContent).toContain("Vị trí đọc trước đó không còn sẵn sàng");
});
function workbookApi({ hidden = false } = {}) {
  requestMock.mockImplementation(async (path) => {
    if (path.includes("/source?")) return { manifest: { sheets: [{ name: "Q1", state: "visible" }, { name: "Q2", state: "visible" }, ...(hidden ? [{ name: "Hidden", state: "hidden" }] : [])] }, source_regions: [] };
    const url = new URL(path, "http://local"), cellRange = url.searchParams.get("cell_range");
    if (cellRange === "INVALID") throw new Error("Địa chỉ ô không hợp lệ.");
    const sheetName = decodeURIComponent(path.split("/sheets/")[1].split("/range")[0]);
    return { sheet_name: sheetName, cell_range: cellRange, range: { column_start: 1, column_end: 6 }, cells: [{ id: "cell", value: "42", origins: [{ type: "xlsx_cell", sheet_name: sheetName, cell: cellRange.split(":")[0] }] }] };
  });
}
it("reopens the last successful Excel sheet, range and selected cell; invalid edits do not replace it", async () => {
  workbookApi(); const doc = report("xlsx"), memory = readerMemory("a", doc);
  const mounted = render(<SourceViewer {...props} report={doc} memory={memory} />);
  await screen.findByRole("table", { name: "Vùng Q1!A1:P32" });
  fireEvent.click(screen.getByRole("tab", { name: "Q2" }));
  await screen.findByRole("table", { name: "Vùng Q2!A1:P32" });
  fireEvent.change(screen.getByLabelText("Địa chỉ ô"), { target: { value: "D10:F16" } });
  fireEvent.click(screen.getByRole("button", { name: "Xem vùng" }));
  fireEvent.click(await screen.findByRole("button", { name: "D10: 42" }));
  fireEvent.change(screen.getByLabelText("Địa chỉ ô"), { target: { value: "INVALID" } });
  fireEvent.click(screen.getByRole("button", { name: "Xem vùng" }));
  await screen.findByText("Địa chỉ ô không hợp lệ.");
  mounted.unmount(); expect(memory.read().workbook).toMatchObject({ sheet: "Q2", range: "D10:F16" });
  render(<SourceViewer {...props} report={doc} memory={memory} />);
  await screen.findByRole("table", { name: "Vùng Q2!D10:F16" });
  expect(screen.getByLabelText("Địa chỉ ô").value).toBe("D10:F16");
  expect(screen.getByRole("tab", { name: "Q2" }).getAttribute("aria-selected")).toBe("true");
});
it("uses one tab stop and arrow keys for sheet changes", async () => {
  workbookApi(); render(<SourceViewer {...props} report={report("xlsx")} />);
  await screen.findByRole("table", { name: "Vùng Q1!A1:P32" });
  const first = screen.getByRole("tab", { name: "Q1" });
  expect(first.tabIndex).toBe(0); expect(screen.getByRole("tab", { name: "Q2" }).tabIndex).toBe(-1);
  fireEvent.keyDown(first, { key: "ArrowRight" });
  await screen.findByRole("table", { name: "Vùng Q2!A1:P32" });
  await waitFor(() => expect(document.activeElement).toBe(screen.getByRole("tab", { name: "Q2" })));
});
it("does not reopen a hidden sheet from a previous visit without a current citation", async () => {
  workbookApi({ hidden: true }); const doc = report("xlsx"), memory = readerMemory("a", doc);
  memory.patch({ workbook: { representation: "chat:xlsx:v1:", sheet: "Hidden", range: "D10:F16", activeCell: "D10" } });
  render(<SourceViewer {...props} report={doc} memory={memory} />);
  await screen.findByRole("table", { name: "Vùng Q1!A1:P32" });
  expect(screen.queryByRole("tab", { name: /Hidden/ })).toBeNull();
  expect(requestMock.mock.calls.some(([path]) => path.includes("/sheets/Hidden/"))).toBe(false);
  expect(screen.getByText(/Trang tính trước đó không còn hiển thị/)).toBeTruthy();
});

it("ignores an older sheet response after a faster sheet selection", async () => {
  let finishOld;
  const source = { manifest: { sheets: [{ name: "Q1", state: "visible" }, { name: "Q2", state: "visible" }] }, source_regions: [] };
  const windowFor = (name) => ({ sheet_name: name, cell_range: "A1:P32", range: { column_start: 1, column_end: 1 }, cells: [{ id: name, value: name, origins: [{ type: "xlsx_cell", cell: "A1" }] }] });
  requestMock.mockImplementation(async (path) => path.includes("/source?") ? source : path.includes("/Q1/") ? new Promise((resolve) => { finishOld = resolve; }) : windowFor("Q2"));
  render(<SourceViewer {...props} report={report("xlsx")} />);
  await waitFor(() => expect(finishOld).toBeTypeOf("function"));
  fireEvent.click(screen.getByRole("tab", { name: "Q2" }));
  await screen.findByRole("table", { name: "Vùng Q2!A1:P32" });
  await act(async () => finishOld(windowFor("Q1")));
  expect(screen.getByRole("table").getAttribute("aria-label")).toBe("Vùng Q2!A1:P32");
  expect(screen.getByRole("tab", { name: "Q2" }).getAttribute("aria-selected")).toBe("true");
});

it("restores the selected Excel cell without scrolling away from the saved reading position", async () => {
  workbookApi(); const doc = report("xlsx"), memory = readerMemory("a", doc);
  memory.patch({ workbook: { representation: "chat:xlsx:v1:", sheet: "Q2", range: "D10:F16", activeCell: "D10", x: .5, y: .75 } });
  render(<SourceViewer {...props} report={doc} memory={memory} />);
  const cell = await screen.findByRole("button", { name: "D10: 42" });
  expect(cell.closest("td").classList.contains("focused")).toBe(true);
  await new Promise((resolve) => requestAnimationFrame(resolve));
  expect(Element.prototype.scrollIntoView).not.toHaveBeenCalled();
  expect(screen.getByText("Q2!D10")).toBeTruthy();
});

it("refreshes native content at the position being read, rather than an older saved anchor", async () => {
  const doc = report("markdown"), memory = readerMemory("a", doc);
  memory.patch({ nativeText: { representation: "chat:markdown:v1:", anchorId: "p70", sourceOffset: 70, offset: -20 } });
  requestMock.mockImplementation(async (path) => page(Number(new URL(path, "http://local").searchParams.get("offset"))));
  render(<SourceViewer {...props} report={doc} memory={memory} />);
  await screen.findByText("Paragraph 70");
  const node = document.querySelector(".rd-native-scroll"); node.scrollTop = 3290; fireEvent.scroll(node);
  fireEvent.click(screen.getByRole("button", { name: "Làm mới" }));
  await screen.findByText("Paragraph 82");
  await waitFor(() => expect(document.querySelector(".rd-native-scroll").scrollTop).toBe(3290));
  expect(requestMock.mock.calls.map(([path]) => new URL(path, "http://local").searchParams.get("offset"))).toEqual(["0", "57", "0", "69"]);
});

it("refreshes Excel without losing a just-scrolled position or its current cell range", async () => {
  vi.spyOn(HTMLElement.prototype, "scrollHeight", "get").mockReturnValue(900);
  vi.spyOn(HTMLElement.prototype, "scrollWidth", "get").mockReturnValue(1000);
  workbookApi(); const doc = report("xlsx"), memory = readerMemory("a", doc);
  memory.patch({ workbook: { representation: "chat:xlsx:v1:", sheet: "Q2", range: "D10:F16", activeCell: "D10", x: 0, y: 0 } });
  render(<SourceViewer {...props} report={doc} memory={memory} />);
  await screen.findByRole("table", { name: "Vùng Q2!D10:F16" });
  const grid = document.querySelector(".rd-xlsx-grid-wrap"); grid.scrollTop = 300; grid.scrollLeft = 100; fireEvent.scroll(grid);
  fireEvent.click(screen.getByRole("button", { name: "Làm mới" }));
  await screen.findByRole("table", { name: "Vùng Q2!D10:F16" });
  await waitFor(() => expect(document.querySelector(".rd-xlsx-grid-wrap").scrollTop).toBe(300));
  expect(document.querySelector(".rd-xlsx-grid-wrap").scrollLeft).toBe(100);
  expect(screen.getByRole("button", { name: "D10: 42" }).closest("td").classList.contains("focused")).toBe(true);
});

it("keeps opened text and its reading position when the next source page fails, then retries the same page", async () => {
  let failNext = true;
  requestMock.mockImplementation(async (path) => {
    const offset = Number(new URL(path, "http://local").searchParams.get("offset"));
    if (offset === 40 && failNext) throw new Error("Network unavailable");
    return page(offset);
  });
  render(<SourceViewer {...props} report={report("markdown")} memory={readerMemory("a", report("markdown"))} />);
  await screen.findByText("Paragraph 0");
  const viewport = document.querySelector(".rd-native-scroll"); viewport.scrollTop = 800; fireEvent.scroll(viewport);
  fireEvent.click(screen.getByRole("button", { name: "Tải thêm nội dung" }));
  await screen.findByRole("alert");
  expect(screen.getByText("Paragraph 0")).toBeTruthy();
  expect(document.querySelector(".rd-native-scroll").scrollTop).toBe(800);
  failNext = false; fireEvent.click(screen.getByRole("button", { name: "Thử tải tiếp" }));
  await screen.findByText("Paragraph 40");
  expect(requestMock.mock.calls.map(([path]) => new URL(path, "http://local").searchParams.get("offset"))).toEqual(["0", "40", "40"]);
});
it("keeps the loaded document readable after a failed refresh", async () => {
  requestMock.mockResolvedValue(page(0));
  const doc = report("docx"), memory = readerMemory("a", doc);
  render(<SourceViewer {...props} report={doc} memory={memory} />);
  await screen.findByText("Paragraph 0");
  const viewport = document.querySelector(".rd-native-scroll"); viewport.scrollTop = 800; fireEvent.scroll(viewport);
  requestMock.mockRejectedValue(new Error("Network unavailable"));
  fireEvent.click(screen.getByRole("button", { name: "Làm mới" }));
  await screen.findByRole("alert");
  expect(screen.getByText("Paragraph 0")).toBeTruthy();
  expect(document.querySelector(".rd-native-scroll").scrollTop).toBe(800);
});
it("keeps an opened Excel grid and selection when refreshing its source fails", async () => {
  workbookApi(); const doc = report("xlsx"), memory = readerMemory("a", doc);
  render(<SourceViewer {...props} report={doc} memory={memory} />);
  const cell = await screen.findByRole("button", { name: "A1: 42" });
  fireEvent.click(cell); requestMock.mockRejectedValue(new Error("Network unavailable"));
  fireEvent.click(screen.getByRole("button", { name: "Làm mới" }));
  await screen.findByRole("alert");
  expect(screen.getByRole("button", { name: "A1: 42" })).toBeTruthy();
  expect(screen.getByRole("button", { name: "A1: 42" }).closest("td").classList.contains("focused")).toBe(true);
});

it("removes cached document content when the server explicitly denies access", async () => {
  requestMock.mockResolvedValue(page(0));
  const doc = report("markdown"); render(<SourceViewer {...props} report={doc} memory={readerMemory("a", doc)} />);
  await screen.findByText("Paragraph 0");
  requestMock.mockRejectedValue(Object.assign(new Error("Denied"), { status: 403 }));
  fireEvent.click(screen.getByRole("button", { name: "Làm mới" }));
  await screen.findByRole("alert");
  expect(screen.queryByText("Paragraph 0")).toBeNull();
  expect(screen.getByRole("alert").textContent).toContain("không còn truy cập");
});
it("removes an Excel grid if the document disappears during a range request", async () => {
  workbookApi(); const doc = report("xlsx"); render(<SourceViewer {...props} report={doc} memory={readerMemory("a", doc)} />);
  await screen.findByRole("button", { name: "A1: 42" });
  requestMock.mockRejectedValue(Object.assign(new Error("Gone"), { status: 404, code: "DOCUMENT_NOT_FOUND" }));
  fireEvent.change(screen.getByLabelText("Địa chỉ ô"), { target: { value: "D10:F16" } });
  fireEvent.click(screen.getByRole("button", { name: "Xem vùng" }));
  await screen.findByRole("alert");
  expect(screen.queryByRole("button", { name: "A1: 42" })).toBeNull();
  expect(screen.queryByRole("tab", { name: "Q1" })).toBeNull();
});
