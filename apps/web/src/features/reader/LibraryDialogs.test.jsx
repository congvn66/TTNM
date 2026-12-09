/** @vitest-environment jsdom */
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { DocumentFolderDialog, FolderDialog, folderOptions } from "./LibraryDialogs.jsx";
import { ConfirmDialog } from "./Chrome.jsx";

afterEach(cleanup);
const project = { id: "p1", name: "Báo cáo quý" };

it("keeps a failed folder form open with its typed name and lets the user retry", async () => {
  const onSave = vi.fn().mockRejectedValueOnce(new Error("Tên thư mục đã tồn tại.")).mockResolvedValueOnce({});
  const onClose = vi.fn();
  render(<FolderDialog project={project} onSave={onSave} onClose={onClose} />);
  const input = screen.getByLabelText("Tên thư mục");
  fireEvent.change(input, { target: { value: "Kết quả kinh doanh" } });
  fireEvent.click(screen.getByRole("button", { name: "Tạo thư mục" }));
  expect(await screen.findByRole("alert")).toHaveProperty("textContent", "Tên thư mục đã tồn tại.");
  expect(input.value).toBe("Kết quả kinh doanh");
  expect(onClose).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Tạo thư mục" }));
  await waitFor(() => expect(onClose).toHaveBeenCalledOnce());
});

it("excludes the edited folder and descendants from parent choices", () => {
  const folders = [{ id: "root", name: "A", parent_id: null }, { id: "child", name: "B", parent_id: "root" }, { id: "other", name: "C", parent_id: null }];
  expect(folderOptions(folders, "root").map((item) => item.id)).toEqual(["other"]);
});

it("loads real folder options and saves a location without changing document contents", async () => {
  const onSave = vi.fn().mockResolvedValue({});
  const load = vi.fn().mockResolvedValue([{ id: "f1", name: "Quý 1", parent_id: null }]);
  render(<DocumentFolderDialog report={{ id: "d", file_name: "Bao-cao.pdf" }} project={project} loadFolders={load} onSave={onSave} onClose={vi.fn()} />);
  const field = await screen.findByLabelText("Vị trí lưu");
  fireEvent.change(field, { target: { value: "f1" } });
  fireEvent.click(screen.getByRole("button", { name: "Lưu vị trí" }));
  await waitFor(() => expect(onSave).toHaveBeenCalledWith("f1"));
});

it("traps modal focus and does not dismiss a confirmation when its API fails", async () => {
  const onClose = vi.fn();
  render(<ConfirmDialog dialog={{ title: "Xóa?", text: "Giữ lịch sử.", confirmLabel: "Xác nhận", onConfirm: vi.fn().mockRejectedValue(new Error("Kết nối bị gián đoạn.")) }} onClose={onClose} />);
  const buttons = screen.getAllByRole("button");
  buttons.at(-1).focus();
  fireEvent.keyDown(document, { key: "Tab" });
  expect(document.activeElement).toBe(buttons[0]);
  fireEvent.click(screen.getByRole("button", { name: "Xác nhận" }));
  expect(await screen.findByRole("alert")).toHaveProperty("textContent", "Kết nối bị gián đoạn.");
  expect(onClose).not.toHaveBeenCalled();
});


it("cannot submit an unknown location after folder loading fails", async () => {
  const onSave = vi.fn();
  const load = vi.fn().mockRejectedValueOnce(new Error("Mất kết nối.")).mockResolvedValueOnce([]);
  render(<DocumentFolderDialog report={{ id: "d", file_name: "Bao-cao.pdf", folder_id: "old" }} project={project} loadFolders={load} onSave={onSave} onClose={vi.fn()} />);
  await screen.findByRole("alert");
  const save = screen.getByRole("button", { name: "Lưu vị trí" });
  expect(save.disabled).toBe(true);
  fireEvent.submit(save.closest("form"));
  expect(onSave).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Tải lại thư mục" }));
  await waitFor(() => expect(save.disabled).toBe(false));
});


it("focuses cancel first for a destructive action and does not submit it on open", async () => {
  const submit = vi.fn();
  render(<ConfirmDialog dialog={{ title: "Đưa vào thùng rác?", text: "Có thể khôi phục sau.", confirmLabel: "Đưa vào thùng rác", danger: true, onConfirm: submit }} onClose={vi.fn()} />);
  await waitFor(() => expect(document.activeElement).toBe(screen.getByRole("button", { name: "Hủy" })));
  expect(submit).not.toHaveBeenCalled();
});
