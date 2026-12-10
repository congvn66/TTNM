/** @vitest-environment jsdom */
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
const { requestMock } = vi.hoisted(() => ({ requestMock: vi.fn() }));
vi.mock("../../shared/api/client.js", () => ({ request: requestMock }));
import { CellCard } from "./CellCard.jsx";
import { DataPanel, EditForm } from "./DataPanel.jsx";
const evidence = { evidence_key: "cell", page_number: 1, current_revision_id: "r1", current_numeric_value: "10", original_numeric_value: "10", revision_count: 1, table_locator: { row_header: "Doanh thu", column_header: "Q1" } };
const props = { evidence, all: [evidence], basePath: "/doc", onSaved: vi.fn(), onCancel: vi.fn(), onConflict: vi.fn() };
afterEach(() => { cleanup(); requestMock.mockReset(); props.onSaved.mockClear(); props.onCancel.mockClear(); props.onConflict.mockClear(); vi.useRealTimers(); });
it("locks fields and cancellation while a save is in flight, and submits once", async () => {
  let finish;
  requestMock.mockImplementation(async (path) => path.includes("dry_run") ? { plain_value: "20" } : new Promise((resolve) => { finish = resolve; }));
  render(<EditForm {...props} />);
  fireEvent.change(screen.getByLabelText("Số đúng"), { target: { value: "20" } });
  fireEvent.submit(screen.getByRole("button", { name: "Lưu" }).closest("form"));
  await waitFor(() => expect(finish).toBeTypeOf("function"));
  expect(screen.getByLabelText("Số đúng").disabled).toBe(true);
  expect(screen.getByLabelText("Ghi chú (không bắt buộc)").disabled).toBe(true);
  expect(screen.getByRole("button", { name: "Hủy" }).disabled).toBe(true);
  expect(screen.getByRole("status", { name: "Trạng thái lưu số liệu" }).textContent).toContain("Đang lưu");
  fireEvent.submit(screen.getByRole("button", { name: "Đang lưu…" }).closest("form"));
  expect(requestMock.mock.calls.filter(([path]) => !path.includes("dry_run"))).toHaveLength(1);
  await act(async () => finish({ revision: { id: "r2", numeric_value: "20" } }));
  expect(props.onSaved).toHaveBeenCalledTimes(1);
});
it("keeps entered values on failure and allows a fresh validation and retry", async () => {
  let fail = true; requestMock.mockImplementation(async (path) => { if (path.includes("dry_run")) return { plain_value: "20" }; if (fail) throw new Error("Không kết nối được."); return { revision: { id: "r2", numeric_value: "20" } }; });
  render(<EditForm {...props} />); fireEvent.change(screen.getByLabelText("Số đúng"), { target: { value: "20" } });
  fireEvent.change(screen.getByLabelText("Ghi chú (không bắt buộc)"), { target: { value: "Đã kiểm tra" } });
  fireEvent.click(screen.getByRole("button", { name: "Lưu" })); await screen.findByRole("alert");
  expect(screen.getByLabelText("Số đúng").value).toBe("20"); expect(screen.getByLabelText("Ghi chú (không bắt buộc)").value).toBe("Đã kiểm tra");
  expect(screen.getByLabelText("Số đúng").disabled).toBe(false);
  fail = false; fireEvent.click(screen.getByRole("button", { name: "Lưu" }));
  await waitFor(() => expect(props.onSaved).toHaveBeenCalledTimes(1));
  expect(requestMock.mock.calls.filter(([path]) => path.includes("dry_run"))).toHaveLength(2);
});
it("does not accept an older preview after the input changes", async () => {
  let finish;
  requestMock.mockImplementation(() => new Promise((resolve) => { finish = resolve; })); render(<EditForm {...props} />);
  fireEvent.change(screen.getByLabelText("Số đúng"), { target: { value: "20" } });
  await waitFor(() => expect(finish).toBeTypeOf("function"), { timeout: 1500 });
  fireEvent.change(screen.getByLabelText("Số đúng"), { target: { value: "30" } });
  await act(async () => finish({ plain_value: "20" }));
  expect(screen.queryByText(/Sẽ đổi/)).toBeNull(); expect(requestMock.mock.calls[0][1].signal.aborted).toBe(true);
});
it("does not interpret a failed resource load as an empty collection", async () => {
  const retry = vi.fn(); render(<DataPanel open data={null} loading={false} error={{ message: "Offline" }} onClose={vi.fn()} onReload={retry} />);
  expect(screen.getByRole("alert").textContent).toContain("Chưa tải được số liệu");
  expect(screen.queryByText("Không có số nào")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Thử tải số liệu" })); expect(retry).toHaveBeenCalledTimes(1);
});
it("offers a way to remove the table filter when only prose contains numbers", async () => {
  render(<DataPanel open data={{ evidences: [{ ...evidence, table_locator: null }] }} loading={false} onClose={vi.fn()} onReload={vi.fn()} />);
  fireEvent.click(screen.getByRole("button", { name: "Xem tất cả số liệu" }));
  expect(screen.getByRole("button", { name: "Sửa" })).toBeTruthy();
});
it("keeps the inspector open if Escape is pressed while saving", async () => {
  let finish; const close = vi.fn();
  requestMock.mockImplementation(async (path) => path.includes("dry_run") ? { plain_value: "20" } : new Promise((resolve) => { finish = resolve; }));
  render(<DataPanel open data={{ evidences: [evidence] }} loading={false} basePath="/doc" onSaved={vi.fn()} onFocus={vi.fn()} onClose={close} onReload={vi.fn()} />);
  fireEvent.click(screen.getByRole("button", { name: "Sửa" })); fireEvent.change(screen.getByLabelText("Số đúng"), { target: { value: "20" } });
  fireEvent.click(screen.getByRole("button", { name: "Lưu" })); await waitFor(() => expect(finish).toBeTypeOf("function"));
  fireEvent.keyDown(screen.getByLabelText("Số đúng"), { key: "Escape" });
  expect(close).not.toHaveBeenCalled(); expect(screen.getByRole("button", { name: "Đóng" }).disabled).toBe(true);
  await act(async () => finish({ revision: { id: "r2", numeric_value: "20" } }));
});

it("keeps the edit on a revision conflict and revalidates against the new revision", async () => {
  let current = "r1";
  requestMock.mockImplementation(async (path) => {
    if (path.includes("dry_run")) return { plain_value: "20" };
    if (current === "r1") throw Object.assign(new Error("Số liệu đã được cập nhật. Kiểm tra lại trước khi lưu."), { code: "EVIDENCE_REVISION_CONFLICT" });
    return { revision: { id: "r3", numeric_value: "20" } };
  });
  const mounted = render(<EditForm {...props} />); fireEvent.change(screen.getByLabelText("Số đúng"), { target: { value: "20" } });
  fireEvent.click(screen.getByRole("button", { name: "Lưu" })); await screen.findByRole("alert");
  expect(props.onConflict).toHaveBeenCalledTimes(1); expect(screen.getByLabelText("Số đúng").value).toBe("20");
  current = "r2"; mounted.rerender(<EditForm {...props} evidence={{ ...evidence, current_revision_id: current, current_numeric_value: "15" }} />);
  fireEvent.click(screen.getByRole("button", { name: "Lưu" }));
  await waitFor(() => expect(props.onSaved).toHaveBeenCalledTimes(1));
  expect(JSON.parse(requestMock.mock.calls.at(-1)[1].body).expected_revision_id).toBe("r2");
  expect(requestMock.mock.calls.filter(([path]) => path.includes("dry_run"))).toHaveLength(2);
});

it("retries revision history without hiding the current value", async () => {
  let fail = true; requestMock.mockImplementation(async () => { if (fail) throw new Error("Offline"); return { revisions: [{ id: "r1", action: "initialize", numeric_value: "10" }] }; });
  render(<DataPanel open data={{ evidences: [{ ...evidence, revision_count: 2 }] }} loading={false} basePath="/doc" onClose={vi.fn()} onReload={vi.fn()} />);
  fireEvent.click(screen.getByRole("button", { name: "Lịch sử" })); await screen.findByText("Chưa tải được lịch sử sửa số liệu.");
  expect(screen.getByRole("button", { name: /Doanh thu.*10/ })).toBeTruthy();
  fail = false; fireEvent.click(screen.getByRole("button", { name: "Thử tải lịch sử" }));
  expect(await screen.findByText("Gốc:")).toBeTruthy(); expect(requestMock).toHaveBeenCalledTimes(2);
});

it("does not steal focus from an edit opened before the inspector's initial focus frame", async () => {
  render(<DataPanel open data={{ evidences: [evidence] }} loading={false} basePath="/doc" onSaved={vi.fn()} onFocus={vi.fn()} onClose={vi.fn()} onReload={vi.fn()} />);
  fireEvent.click(screen.getByRole("button", { name: "Sửa" }));
  const input = screen.getByLabelText("Số đúng"); expect(document.activeElement).toBe(input);
  await new Promise((resolve) => requestAnimationFrame(resolve)); expect(document.activeElement).toBe(input);
});
it("blocks Escape from closing a PDF cell card during its write", async () => {
  let finish; const close = vi.fn(); Element.prototype.scrollIntoView = vi.fn();
  requestMock.mockImplementation(async (path) => path.includes("dry_run") ? { plain_value: "20" } : new Promise((resolve) => { finish = resolve; }));
  render(<div onKeyDown={(event) => { if (event.key === "Escape") close(); }}><CellCard cell={evidence} evidences={[evidence]} notes={[]} checks={[]} basePath="/doc" onClose={close} onSaved={vi.fn()} onConflict={vi.fn()} /></div>);
  fireEvent.click(screen.getByRole("button", { name: "Sửa" })); fireEvent.change(screen.getByLabelText("Số đúng"), { target: { value: "20" } });
  fireEvent.click(screen.getByRole("button", { name: "Lưu" })); await waitFor(() => expect(finish).toBeTypeOf("function"));
  fireEvent.keyDown(screen.getByLabelText("Số đúng"), { key: "Escape" }); expect(close).not.toHaveBeenCalled();
  await act(async () => finish({ revision: { id: "r2", numeric_value: "20" } }));
});
