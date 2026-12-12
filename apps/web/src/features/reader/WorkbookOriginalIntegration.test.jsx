/** @vitest-environment jsdom */
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
const { requestMock } = vi.hoisted(() => ({ requestMock: vi.fn() }));
vi.mock("../../shared/api/client.js", () => ({
  API: "http://localhost:8000",
  request: requestMock,
}));
import { SourceViewer } from "./SourceViewer.jsx";
import { clearQueryCache } from "../../shared/api/queryCache.js";
const report = {
  id: "workbook-original",
  sessionId: "chat",
  source_format: "xlsx",
  file_name: "Doanh-thu.xlsx",
  extraction_status: "ready",
};
const props = { report, onFocus: vi.fn(), onClearFocus: vi.fn() };
const cell = (address, value, kind = "text") => ({
  id: `cell-${address}`,
  value,
  raw_value: value,
  value_kind: kind,
  value_status: "valid",
  origins: [{ type: "xlsx_cell", sheet_name: "Q1", cell: address }],
});
const cells = [
  cell("A1", "Doanh thu"),
  cell("B1", null),
  cell("C1", null),
  cell("A2", "Mức tăng"),
  { ...cell("B2", "0", "number"), number_format: "0.00%" },
  cell("C2", null),
  cell("A3", "Tổng"),
  { ...cell("B3", "1250.5", "number"), number_format: "#,##0.00" },
  cell("C3", null),
];
const windowData = {
  sheet_name: "Q1",
  cell_range: "A1:P32",
  range: { column_start: 1, column_end: 3 },
  merged_ranges: ["A1:B1"],
  cells,
  presentation: {
    styles: {
      0: { font: { name: "Calibri", size_pt: 11, color: "#000000" } },
      1: {
        font: { name: "Arial", size_pt: 18, bold: true, color: "#FFFFFF" },
        fill: "#1E40AF",
        alignment: { horizontal: "center" },
      },
    },
    cell_styles: { A1: "1" },
    columns: {
      1: { width: 25, hidden: true },
      2: { width: 18 },
      3: { width: 8 },
    },
    rows: { 1: { height_pt: 36 }, 2: { height_pt: 20, hidden: true } },
    defaults: { column_width: 8.43, row_height_pt: 15 },
  },
};
beforeEach(() => {
  window.dispatchEvent(new CustomEvent("sourcelens:identity-changed"));
  Element.prototype.scrollIntoView = vi.fn();
  requestMock.mockImplementation(async (path) =>
    path.includes("/source?")
      ? {
          source_regions: [],
          manifest: { sheets: [{ name: "Q1", state: "visible" }] },
        }
      : path.includes("/source-regions/")
        ? cells.find((cell) => path.endsWith(cell.id))
        : windowData,
  );
});
afterEach(() => {
  cleanup();
  clearQueryCache();
  requestMock.mockReset();
  vi.clearAllMocks();
});

it("preserves original cell styles, merged text and dimensions while hiding the original hidden rows and columns", async () => {
  render(<SourceViewer {...props} />);
  const title = await screen.findByRole("button", { name: "A1: Doanh thu" });
  const td = title.closest("td");
  expect(td.dataset.xlsxCell).toBe("B1");
  expect(td.dataset.mergeAnchor).toBe("A1");
  expect(td.colSpan).toBe(1);
  expect(td.style.color).toBe("rgb(255, 255, 255)");
  expect(td.style.backgroundColor).toBe("rgb(30, 64, 175)");
  expect(td.style.fontSize).toBe("24px");
  expect(td.style.textAlign).toBe("center");
  expect(td.closest("tr").style.height).toBe("48px");
  expect(screen.queryByRole("columnheader", { name: "A" })).toBeNull();
  expect(screen.queryByRole("rowheader", { name: "2" })).toBeNull();
  expect(screen.getByRole("button", { name: "B3: 1250.5" }).textContent).toBe(
    "1,250.50",
  );
  const count = requestMock.mock.calls.length;
  fireEvent.click(screen.getByRole("button", { name: "Hiện hàng/cột ẩn" }));
  expect(screen.getByRole("columnheader", { name: "A" })).toBeTruthy();
  expect(screen.getByRole("rowheader", { name: "2" })).toBeTruthy();
  expect(
    screen.getByRole("button", { name: "A1: Doanh thu" }).closest("td").colSpan,
  ).toBe(2);
  const zero = screen.getByRole("button", { name: "B2: 0" });
  expect(zero.textContent).toBe("0.00%");
  fireEvent.click(zero);
  expect(props.onFocus).toHaveBeenCalledWith(
    expect.objectContaining({ source_region_id: "cell-B2", value: "0" }),
  );
  expect(requestMock).toHaveBeenCalledTimes(count);
  expect(cells[4].raw_value).toBe("0");
});

it("temporarily reveals a cited hidden row without mutating the saved workbook presentation", async () => {
  const { rerender } = render(<SourceViewer {...props} />);
  await screen.findByRole("button", { name: "A1: Doanh thu" });
  rerender(
    <SourceViewer
      {...props}
      focus={{
        source_region_id: "cell-B2",
        nonce: 1,
        origins: cells[4].origins,
      }}
    />,
  );
  await screen.findByRole("button", { name: "B2: 0" });
  expect(screen.getByText(/Tạm hiển thị để bạn kiểm tra căn cứ/)).toBeTruthy();
  expect(
    screen
      .getByRole("button", { name: "Hiện hàng/cột ẩn" })
      .getAttribute("aria-pressed"),
  ).toBe("false");
  expect(windowData.presentation.rows["2"].hidden).toBe(true);
  rerender(<SourceViewer {...props} focus={null} />);
  await waitFor(() =>
    expect(screen.queryByRole("rowheader", { name: "2" })).toBeNull(),
  );
});
