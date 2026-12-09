/** @vitest-environment jsdom */
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { Home } from "./Home.jsx";

afterEach(cleanup);
const reports = [{ id: "pdf", file_name: "Bao-cao.pdf", source_format: "pdf", extraction_status: "ready" }, { id: "xlsx", file_name: "So-lieu.xlsx", source_format: "xlsx", extraction_status: "ready" }];

it("filters and searches the member library and offers recovery from empty results", () => {
  const onOpen = vi.fn();
  render(<Home account={{ id: "u" }} reports={reports} onOpen={onOpen} onFile={vi.fn()} onSample={vi.fn()} />);
  fireEvent.click(screen.getByRole("button", { name: "Excel", exact: true }));
  expect(screen.queryByRole("button", { name: "Mở Bao-cao.pdf" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Mở So-lieu.xlsx" }));
  expect(onOpen).toHaveBeenCalledWith("xlsx");
  fireEvent.change(screen.getByLabelText("Tìm trong tài liệu của bạn"), { target: { value: "không tồn tại" } });
  expect(screen.getByText("Không có tài liệu phù hợp")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Xóa bộ lọc" }));
  expect(screen.getByRole("button", { name: "Mở Bao-cao.pdf" })).toBeTruthy();
});
