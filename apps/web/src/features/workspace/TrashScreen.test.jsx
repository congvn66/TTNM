/** @vitest-environment jsdom */
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
const { requestMock } = vi.hoisted(() => ({ requestMock: vi.fn() }));
vi.mock("../../shared/api/client.js", () => ({ request: requestMock }));
vi.mock("../reader/useReports.js", () => ({ useReports: () => ({ reports: [], select: vi.fn() }) }));
vi.mock("./WorkspaceShell.jsx", () => ({ WorkspaceShell: ({ children }) => <main>{children}</main> }));
import TrashScreen from "./TrashScreen.jsx";
const user = { id: "owner", display_name: "An" };
const item = { operation_id: "op1", resource_id: "d1", resource_kind: "document", display_name: "Báo cáo quý.pdf", archived_at: "2026-12-08T10:00:00Z", counts: { documents: 1 }, context: {}, blocked_by: null };
const deferred = () => { let resolve, reject; const promise = new Promise((a, b) => { resolve = a; reject = b; }); return { promise, resolve, reject }; };
beforeEach(() => { requestMock.mockReset(); });
afterEach(() => { cleanup(); vi.useRealTimers(); });

it("keeps restore pending on its row and prevents duplicate submission", async () => {
  const pending = deferred();
  requestMock.mockImplementation((path, options) => options?.method === "POST" ? pending.promise : Promise.resolve({ items: [item], next_cursor: null }));
  render(<TrashScreen user={user} />);
  const button = await screen.findByRole("button", { name: "Khôi phục Báo cáo quý.pdf" });
  fireEvent.click(button); fireEvent.click(button);
  expect(button.disabled).toBe(true);
  expect(requestMock.mock.calls.filter(([, o]) => o?.method === "POST")).toHaveLength(1);
  await act(async () => pending.resolve({ resource_kind: "document", resource_id: "d1", status: "restored" }));
  expect(await screen.findByText("Đã khôi phục Báo cáo quý.pdf.")).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Khôi phục Báo cáo quý.pdf" })).toBeNull();
});

it("offers the required parent instead of a restore button that must fail", async () => {
  requestMock.mockResolvedValue({ items: [{ ...item, blocked_by: { kind: "project", id: "parent" } }], next_cursor: null });
  render(<TrashScreen user={user} />);
  expect(await screen.findByText("Khôi phục dự án chứa mục này trước.")).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Khôi phục Báo cáo quý.pdf" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Tìm dự án" }));
  await waitFor(() => expect(requestMock.mock.calls.some(([path]) => path.includes("kind=project"))).toBe(true));
});

it("keeps errors and the new name in the conflict dialog until restore succeeds", async () => {
  let attempts = 0;
  requestMock.mockImplementation((path, options) => {
    if (options?.method === "POST") {
      attempts++;
      if (attempts < 3) return Promise.reject(Object.assign(new Error("Tên dự án đã tồn tại."), { code: "PROJECT_NAME_CONFLICT" }));
      return Promise.resolve({ resource_kind: "project", resource_id: "p1", status: "restored" });
    }
    return Promise.resolve({ items: [{ ...item, resource_kind: "project", display_name: "Báo cáo quý" }], next_cursor: null });
  });
  render(<TrashScreen user={user} />);
  fireEvent.click(await screen.findByRole("button", { name: "Khôi phục Báo cáo quý" }));
  const dialog = await screen.findByRole("dialog", { name: "Đổi tên và khôi phục" });
  fireEvent.change(within(dialog).getByRole("textbox"), { target: { value: "  Bản khôi phục  " } });
  fireEvent.submit(dialog);
  expect(await within(dialog).findByRole("alert")).toBeTruthy();
  expect(within(dialog).getByRole("textbox").value).toBe("  Bản khôi phục  ");
  fireEvent.submit(dialog);
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  expect(screen.getByText("Đã khôi phục Bản khôi phục.")).toBeTruthy();
  expect(JSON.parse(requestMock.mock.calls.filter(([,o]) => o?.method === "POST").at(-1)[1].body)).toEqual({ name: "Bản khôi phục" });
});

it("keeps loaded rows when refresh fails and provides retry", async () => {
  requestMock.mockResolvedValueOnce({ items: [item], next_cursor: null }).mockRejectedValueOnce(new Error("Mất kết nối."));
  render(<TrashScreen user={user} />);
  await screen.findByText(item.display_name);
  fireEvent.click(screen.getByRole("button", { name: "Tải lại thùng rác" }));
  expect(await screen.findByText("Mất kết nối.")).toBeTruthy();
  expect(screen.getByText(item.display_name)).toBeTruthy();
  expect(screen.getByRole("button", { name: "Thử lại" })).toBeTruthy();
});

it("does not let a late old-account fetch display private rows", async () => {
  const old = deferred();
  requestMock.mockImplementation(() => old.promise);
  const view = render(<TrashScreen user={user} />);
  requestMock.mockResolvedValue({ items: [], next_cursor: null });
  view.rerender(<TrashScreen user={{ id: "other" }} />);
  await screen.findByText("Thùng rác đang trống");
  await act(async () => old.resolve({ items: [item], next_cursor: null }));
  expect(screen.queryByText(item.display_name)).toBeNull();
});

it("keeps pagination usable when the last visible item is restored", async () => {
  requestMock.mockImplementation((path, options) => {
    if (options?.method === "POST") return Promise.resolve({ resource_kind: "document", resource_id: "d1" });
    if (path.includes("cursor=next")) return Promise.resolve({ items: [{ ...item, operation_id: "op2", display_name: "Trang sau.md" }], next_cursor: null });
    return Promise.resolve({ items: [item], next_cursor: "next" });
  });
  render(<TrashScreen user={user} />);
  fireEvent.click(await screen.findByRole("button", { name: "Khôi phục Báo cáo quý.pdf" }));
  await screen.findByText("Đã khôi phục các mục trên trang này");
  fireEvent.click(screen.getByRole("button", { name: "Xem thêm" }));
  expect(await screen.findByText("Trang sau.md")).toBeTruthy();
});

it("excludes a restored operation from an older in-flight list", async () => {
  const old = deferred(); let lists = 0;
  requestMock.mockImplementation((path, options) => {
    if (options?.method === "POST") return Promise.resolve({ resource_kind: "document", resource_id: "d1" });
    lists++; return lists === 1 ? Promise.resolve({ items: [item], next_cursor: null }) : old.promise;
  });
  render(<TrashScreen user={user} />);
  await screen.findByText(item.display_name);
  fireEvent.click(screen.getByRole("button", { name: "Tải lại thùng rác" }));
  fireEvent.click(screen.getByRole("button", { name: "Khôi phục Báo cáo quý.pdf" }));
  await screen.findByText("Đã khôi phục Báo cáo quý.pdf.");
  await act(async () => old.resolve({ items: [item], next_cursor: null }));
  expect(screen.queryByRole("button", { name: "Khôi phục Báo cáo quý.pdf" })).toBeNull();
});
