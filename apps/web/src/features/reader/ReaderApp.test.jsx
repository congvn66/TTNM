/** @vitest-environment jsdom */
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
const { requestMock } = vi.hoisted(() => ({ requestMock: vi.fn() }));
vi.mock("../../shared/api/client.js", () => ({ API: "http://localhost:8000", request: requestMock }));
vi.mock("pdfjs-dist", () => ({ GlobalWorkerOptions: {}, getDocument: () => ({ promise: Promise.reject(new Error("no pdf in test")), destroy: vi.fn() }) }));
import ReaderApp, { rereadSummary } from "./ReaderApp.jsx";
import { clearQueryCache } from "../../shared/api/queryCache.js";
import { pairNotes } from "./useConversation.js";
import { friendlyError } from "./Notes.jsx";
import { ThemeProvider } from "../theme/ThemeProvider.jsx";

const ready = { id: "doc", file_name: "Bao-cao.pdf", page_count: 3, extraction_status: "ready", created_at: "2026-11-26T10:00:00Z" };
const cell = (key, row, rowIndex, value) => ({ evidence_key: key, page_number: 1, bbox: [0.1, 0.1, 0.2, 0.2], raw_text: String(value), method_label: "đọc từ ô bảng", current_numeric_value: String(value), data_status: "valid", table_locator: { table_region_key: "t", row_index: rowIndex, column_index: 1, row_header: row, column_header: "Doanh thu · Quý 2/2026" } });
const evidences = [cell("a", "Bắc", 1, 10), cell("b", "Nam", 2, 20), cell("t", "Tổng", 3, 30)];

function api({ documents = [ready], messages = [], onAsk } = {}) {
  const state = { documents, messages };
  requestMock.mockImplementation(async (path, options) => {
    if (path === "/api/v1/sessions" && (!options || options.method === undefined || options.method === "GET")) return { sessions: [{ id: "s", title: "Báo cáo của tôi", documents: state.documents, messages: [] }] };
    if (path === "/api/v1/sessions/s") return { session: { id: "s", documents: state.documents, messages: state.messages } };
    if (path.startsWith("/api/v1/sessions/s/messages?")) return { messages: state.messages.map((message, index) => ({ ...message, sequence_no: index + 1 })), has_more: false, latest_sequence: state.messages.length, conversation_revision: JSON.stringify(state.messages) };
    if (path.endsWith("/evidences")) return { data_revision: 0, evidences };
    if (path.endsWith("/brief")) return { status: "ready", brief: { structured_answer: { answer: "Báo cáo doanh thu quý 2/2026 của công ty mẫu.\n- Tổng doanh thu đạt 30.\nCần chú ý: số liệu chưa kiểm toán.", evidence: [{ kind: "data", page: 1, value: "30", raw_text: "30", label: "Tổng · Quý 2", evidence_key: "t", data_status: "valid", bbox: [0.1, 0.1, 0.2, 0.2] }] } } };
    if (path.endsWith("/messages") && options?.method === "POST") return onAsk(state, JSON.parse(options.body));
    return {};
  });
  return state;
}

beforeEach(() => { clearQueryCache(); localStorage.clear(); Element.prototype.scrollTo = vi.fn(); });
afterEach(() => { clearQueryCache(); cleanup(); requestMock.mockReset(); vi.useRealTimers(); });

const renderApp = () => render(<ThemeProvider><ReaderApp /></ThemeProvider>);

it("opens on the home screen with the drop zone, the sample and the reports in the sidebar", async () => {
  api();
  renderApp();
  expect(await screen.findByText("Kéo tài liệu vào đây")).toBeTruthy();
  expect(screen.getByText("Xem báo cáo mẫu")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Bao-cao" }));
  expect(await screen.findByText(/Báo cáo doanh thu quý 2\/2026/)).toBeTruthy();
  expect(screen.getByText("Cần chú ý")).toBeTruthy();
  expect(screen.queryByText(/Đọc được/)).toBeNull();
});

it("keeps the question box usable while the AI answers, then shows the answer with a tappable number", async () => {
  let release;
  api({ onAsk: (state, body) => new Promise((resolve) => { release = () => {
    state.messages = [
      { id: "q", role: "user", document_id: "doc", body: body.question },
      { id: "a", role: "assistant", document_id: "doc", reply_to_message_id: "q", status: "completed", body: "Tổng là 30.", structured_answer: { answer: "Tổng là 30.", evidence: [{ kind: "data", page: 1, value: "30", raw_text: "30", label: "Tổng · Quý 2", evidence_key: "t", data_status: "valid", bbox: [0.1, 0.1, 0.2, 0.2] }] } },
    ];
    resolve({ assistant_message: state.messages[1] });
  }; }) });
  localStorage.setItem("sourcelens-report-v2", "doc");
  renderApp();
  const box = await screen.findByLabelText("Câu hỏi về báo cáo");
  fireEvent.change(box, { target: { value: "Tổng là bao nhiêu?" } });
  fireEvent.keyDown(box, { key: "Enter" });
  expect(await screen.findByText(/Đang trả lời…/)).toBeTruthy();
  expect(box.disabled).toBe(false);
  await act(async () => { release(); });
  const answer = await waitFor(() => { const node = document.querySelector(".rd-qa .rd-answer"); if (!node) throw new Error("no answer yet"); return node; });
  expect(answer.textContent).toBe("Tổng là 30.");
  const chip = answer.querySelector(".rd-chip");
  expect(chip.textContent).toBe("30");
  fireEvent.click(chip);
  expect(chip.getAttribute("aria-pressed")).toBe("true");
});

it("shows a failed question with a way to retry", async () => {
  api({ onAsk: async () => { throw new Error("Dịch vụ AI đang bận."); } });
  localStorage.setItem("sourcelens-report-v2", "doc");
  renderApp();
  const box = await screen.findByLabelText("Câu hỏi về báo cáo");
  fireEvent.change(box, { target: { value: "Hỏi gì đó" } });
  fireEvent.keyDown(box, { key: "Enter" });
  const failure = await screen.findByText(friendlyError(new Error("Dịch vụ AI đang bận.")));
  expect(within(failure.closest("article")).getByRole("button", { name: "Thử lại" })).toBeTruthy();
});

it("shows reading progress, then announces when the report is ready", async () => {
  const state = api({ documents: [{ ...ready, extraction_status: "processing", created_at: new Date().toISOString() }] });
  localStorage.setItem("sourcelens-report-v2", "doc");
  renderApp();
  expect(await screen.findByRole("heading", { name: /Đang đọc báo cáo/ })).toBeTruthy();
  expect(screen.queryByRole("progressbar")).toBeNull();
  expect(screen.getByText(/Chưa có ước tính thời gian hoàn tất/)).toBeTruthy();
  state.documents = [ready];
  await waitFor(() => expect(screen.getByText("Bao-cao.pdf đã sẵn sàng")).toBeTruthy(), { timeout: 4000 });
});

it("pairs answers with their questions even when replies come first", () => {
  const notes = pairNotes([
    { id: "a2", role: "assistant", reply_to_message_id: "q2" },
    { id: "q1", role: "user" },
    { id: "a1", role: "assistant", reply_to_message_id: "q1" },
    { id: "q2", role: "user" },
  ]);
  expect(notes.map((note) => [note.question?.id, note.reply?.id])).toEqual([["q1", "a1"], ["q2", "a2"]]);
});

it("pairs replies without a question link by time order", () => {
  const notes = pairNotes([
    { id: "q1", role: "user" }, { id: "a1", role: "assistant" },
    { id: "q2", role: "user" }, { id: "a2", role: "assistant" },
  ]);
  expect(notes.map((note) => [note.question?.id, note.reply?.id])).toEqual([["q1", "a1"], ["q2", "a2"]]);
});

it("says how many answers need asking again after a re-read, only when there are some", () => {
  expect(rereadSummary({ file_name: "A.pdf", extraction_history: [{}, { affected_message_ids: ["m1", "m2"] }] })).toBe("Đã đọc lại A.pdf · 2 câu trả lời cần hỏi lại");
  expect(rereadSummary({ file_name: "A.pdf", extraction_history: [{}, { affected_message_ids: [] }] })).toBe("Đã đọc lại A.pdf");
});

it("shows a waiting card with a stop button for an answer the worker is still writing", async () => {
  api({ messages: [
    { id: "q", role: "user", document_id: "doc", body: "Hỏi chậm" },
    { id: "a", role: "assistant", document_id: "doc", status: "processing", body: "", created_at: new Date().toISOString() },
  ] });
  localStorage.setItem("sourcelens-report-v2", "doc");
  renderApp();
  expect(await screen.findByText(/Đang trả lời…/)).toBeTruthy();
  expect(screen.getByRole("button", { name: "Dừng" })).toBeTruthy();
});

it("a pick cancelled on a project's upload button does not send the next file, from the main button, into that project", async () => {
  // The project was kept until the next change event, so a cancelled pick sent the next upload,
  // made with any button, into that project.
  api();
  const base = requestMock.getMockImplementation();
  const posted = [];
  requestMock.mockImplementation(async (path, options) => {
    if (path === "/api/v1/projects" && !options?.method) return { projects: [{ id: "p1", name: "Báo cáo của tôi" }, { id: "p2", name: "Ngân hàng 2025" }] };
    if (options?.method === "POST" && path.endsWith("/documents")) {
      posted.push(path);
      return { session_id: "s", document: { ...ready, id: `new-${posted.length}`, file_name: "moi.pdf", extraction_status: "queued" } };
    }
    return base(path, options);
  });
  render(<ThemeProvider><ReaderApp user={{ id: "u1", email: "a@example.test", display_name: "A", is_guest: false }} /></ThemeProvider>);
  const picker = () => document.querySelector(".rd-app > input[type=file]");
  const pick = () => fireEvent.change(picker(), { target: { files: [new File(["%PDF-1.4"], "moi.pdf", { type: "application/pdf" })] } });

  fireEvent.click(await screen.findByRole("button", { name: "Tải lên vào Ngân hàng 2025" }));
  pick();
  await waitFor(() => expect(posted).toEqual(["/api/v1/projects/p2/documents"]));

  fireEvent.click(screen.getByRole("button", { name: "Tải lên vào Ngân hàng 2025" })); // ...and the person cancels the picker
  fireEvent.click(screen.getByRole("button", { name: /^Tải lên$/ }));
  pick();
  await waitFor(() => expect(posted).toHaveLength(2));
  expect(posted[1]).toBe("/api/v1/sessions/s/documents");
});

it("archives a project with one request instead of deleting each document", async () => {
  let deleted = false;
  requestMock.mockImplementation(async (path, options) => {
    if (path === "/api/v1/projects") return { projects: deleted ? [] : [{ id: "p", name: "Dự án kiểm tra" }] };
    if (path === "/api/v1/sessions") return { sessions: deleted ? [] : [{ id: "s", project_id: "p", documents: [ready], messages: [] }] };
    if (path === "/api/v1/projects/p?include_documents=true" && options?.method === "DELETE") { deleted = true; return { status: "archived" }; }
    return {};
  });
  render(<ThemeProvider><ReaderApp user={{ id: "u", display_name: "An" }} onNavigate={vi.fn()} /></ThemeProvider>);
  fireEvent.click(await screen.findByRole("button", { name: "Tùy chọn dự án Dự án kiểm tra" }));
  fireEvent.click(screen.getByRole("menuitem", { name: "Xóa" }));
  fireEvent.click(screen.getByRole("button", { name: "Đưa vào thùng rác" }));
  await waitFor(() => expect(deleted).toBe(true));
  expect(requestMock.mock.calls.filter(([, options]) => options?.method === "DELETE").map(([path]) => path)).toEqual(["/api/v1/projects/p?include_documents=true"]);
  expect(await screen.findByText("Đã chuyển Dự án kiểm tra vào thùng rác.")).toBeTruthy();
});

it("keeps an unsent question after leaving the reader and returning to the same document", async () => {
  api(); localStorage.setItem("sourcelens-report-v2", "doc");
  const first = renderApp(); const input = await screen.findByLabelText("Câu hỏi về báo cáo");
  fireEvent.change(input, { target: { value: "Câu hỏi đang soạn" } }); first.unmount();
  renderApp();
  expect((await screen.findByLabelText("Câu hỏi về báo cáo")).value).toBe("Câu hỏi đang soạn");
});

it("keeps Ctrl+K inside the modal instead of sending focus to the sidebar behind it", async () => {
  api(); localStorage.setItem("sourcelens-report-v2", "doc");
  render(<ThemeProvider><ReaderApp user={{ id: "person", display_name: "An" }} /></ThemeProvider>);
  fireEvent.click(await screen.findByRole("button", { name: "Tùy chọn Bao-cao.pdf" }));
  fireEvent.click(screen.getByRole("menuitem", { name: "Đổi tên" }));
  const dialog = await screen.findByRole("dialog");
  const input = dialog.querySelector("input");
  await waitFor(() => expect(document.activeElement).toBe(input));
  expect(fireEvent.keyDown(input, { key: "k", ctrlKey: true })).toBe(false);
  expect(fireEvent.keyDown(input, { key: "k", metaKey: true })).toBe(false);
  await new Promise((resolve) => requestAnimationFrame(resolve));
  expect(document.activeElement).toBe(input);
});

it("reuses numbers and overview when switching back to a recently opened report", async () => {
  api({ documents: [ready, { ...ready, id: "doc-b", file_name: "Second.pdf" }] });
  localStorage.setItem("sourcelens-report-v2", "doc"); renderApp();
  await screen.findByText(/Báo cáo doanh thu quý 2/);
  fireEvent.click(screen.getByRole("button", { name: "Second" }));
  await waitFor(() => expect(requestMock.mock.calls.some(([path]) => path.includes("/documents/doc-b/evidences"))).toBe(true));
  fireEvent.click(screen.getByRole("button", { name: "Bao-cao" }));
  await screen.findByText(/Báo cáo doanh thu quý 2/);
  expect(requestMock.mock.calls.filter(([path]) => path.endsWith("/documents/doc/evidences"))).toHaveLength(1);
  expect(requestMock.mock.calls.filter(([path]) => path.endsWith("/documents/doc/brief"))).toHaveLength(1);
});
it("shows and recovers an evidence error in the real reader inspector", async () => {
  api(); const base = requestMock.getMockImplementation(); let fail = true;
  requestMock.mockImplementation((path, options) => path.endsWith("/evidences") && fail ? Promise.reject(new Error("Offline")) : base(path, options));
  localStorage.setItem("sourcelens-report-v2", "doc"); renderApp();
  fireEvent.click(await screen.findByRole("button", { name: "Số liệu" }));
  const inspector = screen.getByRole("region", { name: "Số liệu" });
  expect((await within(inspector).findByRole("alert")).textContent).toContain("Chưa tải được số liệu");
  fail = false; fireEvent.click(within(inspector).getByRole("button", { name: "Thử tải số liệu" }));
  await waitFor(() => expect(within(inspector).getAllByRole("button", { name: "Sửa" })).toHaveLength(3));
  expect(within(inspector).queryByRole("alert")).toBeNull();
});

it("closes the inspector on a report change and only reopens it after a new action", async () => {
  api({ documents: [ready, { ...ready, id: "doc-b", file_name: "Second.pdf" }] });
  localStorage.setItem("sourcelens-report-v2", "doc"); renderApp();
  fireEvent.click(await screen.findByRole("button", { name: "Số liệu" }));
  expect(await screen.findByRole("region", { name: "Số liệu" })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Second" }));
  await waitFor(() => expect(requestMock.mock.calls.some(([path]) => path.includes("/documents/doc-b/evidences"))).toBe(true));
  expect(screen.queryByRole("region", { name: "Số liệu" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Bao-cao" }));
  await screen.findByText(/Báo cáo doanh thu quý 2/);
  expect(screen.queryByRole("region", { name: "Số liệu" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Số liệu" }));
  expect(await screen.findByRole("region", { name: "Số liệu" })).toBeTruthy();
});
