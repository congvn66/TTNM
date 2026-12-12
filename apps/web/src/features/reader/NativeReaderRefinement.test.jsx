/** @vitest-environment jsdom */
import {
  act,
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
// Indexed compatibility reader; original DOCX behavior has its own regression suite.
import { IndexedSourceViewer as SourceViewer } from "./SourceViewer.jsx";
import { clearQueryCache } from "../../shared/api/queryCache.js";
const props = { onFocus: vi.fn(), onClearFocus: vi.fn() };
const report = (format) => ({
  id: format,
  sessionId: "chat",
  source_format: format,
  file_name: `Bao-cao.${format}`,
  extraction_status: "ready",
});
beforeEach(() => {
  window.dispatchEvent(new CustomEvent("sourcelens:identity-changed"));
  Element.prototype.scrollIntoView = vi.fn();
});
afterEach(() => {
  cleanup();
  clearQueryCache();
  requestMock.mockReset();
  vi.clearAllMocks();
  vi.unstubAllGlobals();
});

it.each(["docx", "markdown"])(
  "opens a loaded heading through the outline and changes reading size for %s",
  async (format) => {
    requestMock.mockResolvedValue({
      source_regions: [
        {
          id: "h",
          kind: "heading",
          text: "Kết quả quý",
          origins: [
            {
              type: format === "docx" ? "docx_block" : "md_span",
              heading_path: ["Kết quả quý"],
            },
          ],
        },
        { id: "p", kind: "paragraph", text: "Nội dung báo cáo", origins: [] },
      ],
    });
    render(<SourceViewer {...props} report={report(format)} />);
    await screen.findByText("Nội dung báo cáo");
    fireEvent.click(screen.getByRole("button", { name: "Mục lục" }));
    const outline = screen.getByRole("navigation", {
      name: "Mục lục tài liệu",
    });
    fireEvent.click(outline.querySelector("button"));
    expect(Element.prototype.scrollIntoView).toHaveBeenCalled();
    expect(document.activeElement).toBe(
      screen
        .getByRole("heading", { name: "Kết quả quý" })
        .querySelector("button"),
    );
    fireEvent.change(
      screen.getByRole("combobox", { name: "Cỡ chữ tài liệu" }),
      { target: { value: "20" } },
    );
    expect(
      document
        .querySelector(".rd-native-paper")
        .style.getPropertyValue("--reading-size"),
    ).toBe("20px");
    fireEvent.click(screen.getByRole("button", { name: "Vị trí nguồn" }));
    expect(
      document
        .querySelector(".rd-native-paper")
        .classList.contains("show-source-locations"),
    ).toBe(true);
  },
);

it("renders Markdown lists, links and code safely without loading remote images or executing HTML", async () => {
  requestMock.mockResolvedValue({
    source_regions: [
      {
        id: "p",
        kind: "paragraph",
        text: "- Mục đầu\n- **Mục đậm**\n\n[Tham khảo](https://example.com)\n\n![Biểu đồ](https://private.example/pixel.png)\n\n<script>alert(1)</script>",
        origins: [{ type: "md_span", line_start: 2, line_end: 7 }],
      },
      {
        id: "code",
        kind: "code",
        text: "<button>không chạy</button>",
        origins: [{ type: "md_span", line_start: 8, line_end: 10 }],
      },
    ],
  });
  render(<SourceViewer {...props} report={report("markdown")} />);
  await screen.findByRole("link", { name: "Tham khảo" });
  expect(screen.getAllByRole("listitem")).toHaveLength(2);
  expect(screen.getByText("Mục đậm").tagName).toBe("STRONG");
  expect(
    screen.getByRole("link", { name: "Tham khảo" }).getAttribute("rel"),
  ).toBe("noopener noreferrer");
  expect(document.querySelector("img,script")).toBeNull();
  expect(screen.getByLabelText("Khối mã trong tài liệu").textContent).toBe(
    "<button>không chạy</button>",
  );
  fireEvent.click(
    screen.getByRole("button", { name: "Chọn căn cứ · Dòng 2–7" }),
  );
  expect(props.onFocus).toHaveBeenCalledWith(
    expect.objectContaining({ source_region_id: "p" }),
  );
});

it("offers a clear empty outline without fetching the entire document", async () => {
  requestMock.mockResolvedValue({
    source_regions: [
      { id: "p", kind: "paragraph", text: "Chưa có đề mục", origins: [] },
    ],
  });
  render(<SourceViewer {...props} report={report("docx")} />);
  await screen.findByText("Chưa có đề mục");
  fireEvent.click(screen.getByRole("button", { name: "Mục lục" }));
  expect(screen.getByText(/Phần đang mở chưa có tiêu đề/)).toBeTruthy();
  expect(requestMock).toHaveBeenCalledTimes(1);
});

it("shows exact zero and formula, and toggles worksheet wrapping and density without extra calls", async () => {
  requestMock.mockImplementation(async (path) =>
    path.includes("/source?")
      ? {
          source_regions: [],
          manifest: { sheets: [{ name: "Q1", state: "visible" }] },
        }
      : {
          sheet_name: "Q1",
          cell_range: "A1:P32",
          range: { column_start: 1, column_end: 2 },
          cells: [
            {
              id: "zero",
              value: "0",
              value_kind: "number",
              origins: [{ type: "xlsx_cell", sheet_name: "Q1", cell: "A1" }],
            },
            {
              id: "formula",
              value: "12.50",
              formula: "=SUM(A1:A2)",
              value_kind: "formula",
              origins: [{ type: "xlsx_cell", sheet_name: "Q1", cell: "B1" }],
            },
          ],
        },
  );
  render(<SourceViewer {...props} report={report("xlsx")} />);
  fireEvent.click(await screen.findByRole("button", { name: "A1: 0" }));
  expect(
    screen.getByLabelText("Nội dung ô đang chọn").querySelector("output")
      .textContent,
  ).toBe("0");
  fireEvent.click(screen.getByRole("button", { name: /B1: công thức/ }));
  await waitFor(() =>
    expect(
      screen.getByLabelText("Nội dung ô đang chọn").querySelector("output")
        .textContent,
    ).toBe("=SUM(A1:A2)"),
  );
  const count = requestMock.mock.calls.length;
  fireEvent.click(screen.getByRole("button", { name: "Ngắt dòng ô" }));
  fireEvent.click(screen.getByRole("button", { name: "Hàng gọn" }));
  expect(
    document.querySelector(".rd-native-xlsx").classList.contains("wrap-cells"),
  ).toBe(true);
  expect(
    document
      .querySelector(".rd-native-xlsx")
      .classList.contains("compact-rows"),
  ).toBe(true);
  expect(requestMock).toHaveBeenCalledTimes(count);
});

it("loads the next window once near the end of the viewport without eagerly reading the entire file", async () => {
  const observers = [];
  class Observer {
    constructor(callback, options) {
      this.callback = callback;
      this.options = options;
      this.observe = vi.fn();
      this.disconnect = vi.fn();
      observers.push(this);
    }
  }
  vi.stubGlobal("IntersectionObserver", Observer);
  requestMock.mockImplementation(async (path) => {
    const offset = Number(
      new URL(path, "http://local").searchParams.get("offset") ?? 0,
    );
    return {
      offset,
      next_offset: offset === 0 ? 40 : null,
      source_regions: [
        {
          id: `p${offset}`,
          kind: "paragraph",
          text: `Đoạn ${offset}`,
          origins: [],
        },
      ],
    };
  });
  render(<SourceViewer {...props} report={report("docx")} />);
  await screen.findByText("Đoạn 0");
  await waitFor(() =>
    expect(
      observers.some((observer) => observer.observe.mock.calls.length),
    ).toBe(true),
  );
  expect(requestMock).toHaveBeenCalledTimes(1);
  const observer = observers.find((item) => item.observe.mock.calls.length);
  expect(observer.options.root).toBe(
    screen.getByRole("region", { name: "Nội dung tài liệu" }),
  );
  await act(async () => {
    observer.callback([{ isIntersecting: true }]);
    observer.callback([{ isIntersecting: true }]);
  });
  await screen.findByText("Đoạn 40");
  expect(
    requestMock.mock.calls.map(([path]) =>
      new URL(path, "http://local").searchParams.get("offset"),
    ),
  ).toEqual(["0", "40"]);
});
