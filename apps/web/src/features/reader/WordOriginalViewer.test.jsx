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
const { bytesMock, renderMock, requestMock } = vi.hoisted(() => ({
  bytesMock: vi.fn(),
  renderMock: vi.fn(),
  requestMock: vi.fn(),
}));
vi.mock("./documentBytes.js", () => ({ loadDocumentBytes: bytesMock }));
vi.mock("docx-preview", () => ({ renderAsync: renderMock }));
vi.mock("../../shared/api/client.js", () => ({
  API: "http://localhost:8000",
  request: requestMock,
}));
import { SourceViewer } from "./SourceViewer.jsx";
import { findWordSource, WORD_FRAME_HTML } from "./WordOriginalViewer.jsx";
const report = {
  id: "doc",
  sessionId: "chat",
  version_id: "version",
  source_format: "docx",
  file_name: "Bao-cao.docx",
  extraction_status: "queued",
};
const props = { report, onFocus: vi.fn(), onClearFocus: vi.fn() };
const fixture =
  '<div class="sl-word-wrapper"><section class="sl-word" style="width:794px"><header>Tiêu đề đầu trang</header><article><p style="font-family:Times New Roman;font-size:24pt;font-weight:bold">Báo cáo gốc</p><table><tbody><tr><td rowspan="2">Khu vực</td><td>120</td></tr><tr><td>0</td></tr></tbody></table></article><footer>Cuối trang</footer></section></div>';
function frameLoad() {
  const frame = screen.getByTitle("Bản gốc Bao-cao.docx");
  frame.contentDocument.open();
  frame.contentDocument.write(WORD_FRAME_HTML);
  frame.contentDocument.close();
  fireEvent.load(frame);
  return frame;
}
beforeEach(() => {
  bytesMock.mockResolvedValue(new Uint8Array([80, 75, 3, 4]).buffer);
  renderMock.mockImplementation(async (bytes, body, styles) => {
    body.innerHTML = fixture;
    const style = body.ownerDocument.createElement("style");
    style.textContent = ".sl-word td{border:1px solid #123456}";
    styles.append(style);
  });
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.resetAllMocks();
});

it("uses the original file even before extraction, preserving original styling and page furniture", async () => {
  render(<SourceViewer {...props} />);
  const frame = frameLoad();
  await waitFor(() => expect(frame.style.visibility).toBe("visible"));
  expect(bytesMock).toHaveBeenCalledWith(
    report,
    expect.objectContaining({ signal: expect.any(AbortSignal) }),
  );
  expect(renderMock.mock.calls[0][0]).toBeInstanceOf(ArrayBuffer);
  expect(frame.contentDocument.querySelector("article p").style.fontSize).toBe(
    "24pt",
  );
  expect(frame.contentDocument.querySelector("header").textContent).toBe(
    "Tiêu đề đầu trang",
  );
  expect(frame.contentDocument.querySelector("td").rowSpan).toBe(2);
  expect(requestMock).not.toHaveBeenCalled();
  expect(screen.queryByText("Đang chuẩn bị tài liệu")).toBeNull();
});

it("isolates the renderer and disables executable HTML, external resources and altChunks", async () => {
  render(<SourceViewer {...props} />);
  const frame = frameLoad();
  await waitFor(() => expect(renderMock).toHaveBeenCalled());
  expect(frame.getAttribute("sandbox")).toBe("allow-same-origin");
  const policy = frame.contentDocument.querySelector(
    'meta[http-equiv="Content-Security-Policy"]',
  ).content;
  expect(policy).toContain("default-src 'none'");
  expect(policy).toContain("img-src data: blob:");
  expect(renderMock.mock.calls[0][3]).toMatchObject({
    ignoreFonts: false,
    ignoreWidth: false,
    ignoreHeight: false,
    renderHeaders: true,
    renderFooters: true,
    renderAltChunks: false,
    ignoreLastRenderedPageBreak: false,
  });
});

it("shows a retryable error rather than silently replacing the original with extracted paragraphs", async () => {
  bytesMock.mockRejectedValueOnce(new Error("offline"));
  render(<SourceViewer {...props} />);
  frameLoad();
  await screen.findByRole("alert");
  expect(screen.getByRole("link", { name: "Tải tệp gốc" })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Thử mở lại" }));
  await waitFor(() => expect(renderMock).toHaveBeenCalled());
  expect(bytesMock.mock.calls[1][1].force).toBe(true);
});

it("does not publish a late render after identity was revoked", async () => {
  let resolve;
  bytesMock.mockReturnValue(
    new Promise((done) => {
      resolve = done;
    }),
  );
  render(<SourceViewer {...props} />);
  frameLoad();
  await waitFor(() => expect(bytesMock).toHaveBeenCalled());
  await act(async () => {
    window.dispatchEvent(new CustomEvent("sourcelens:identity-changed"));
    resolve(new ArrayBuffer(4));
  });
  expect(renderMock).not.toHaveBeenCalled();
  expect(screen.getByRole("alert").textContent).toContain(
    "Phiên truy cập đã thay đổi",
  );
});

it("resolves and highlights a verified citation against the original Word DOM", async () => {
  requestMock.mockResolvedValue({
    id: "r1",
    document_version_id: "version",
    text: "Báo cáo gốc",
    origins: [{ type: "docx_block", block_index: 0 }],
  });
  render(
    <SourceViewer {...props} focus={{ source_region_id: "r1", nonce: 1 }} />,
  );
  const frame = frameLoad();
  await waitFor(() =>
    expect(
      frame.contentDocument.querySelector(".sl-source-highlight")?.textContent,
    ).toBe("Báo cáo gốc"),
  );
  expect(requestMock.mock.calls[0][0]).toBe(
    "/api/v1/sessions/chat/documents/doc/source-regions/r1",
  );
});

it("refuses ambiguous text fallback and correctly maps a merged table cell", () => {
  const doc = document.implementation.createHTMLDocument();
  doc.body.innerHTML = fixture;
  const cell = findWordSource(doc, {
    text: "0",
    origins: [{ type: "docx_table_cell", table_index: 0, row: 2, column: 2 }],
  });
  expect(cell.textContent).toBe("0");
  const article = doc.querySelector("article");
  article.append(doc.querySelector("p").cloneNode(true));
  expect(
    findWordSource(doc, {
      text: "Báo cáo gốc",
      origins: [{ type: "docx_block", block_index: 99 }],
    }),
  ).toBeNull();
  expect(
    findWordSource(doc, {
      text: "Báo cáo gốc",
      origins: [{ type: "docx_block", block_index: 0 }],
    }),
  ).toBeNull();
});

it("restores the original Word reading position only after the page height has been laid out", async () => {
  vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(640);
  vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockReturnValue(300);
  vi.spyOn(HTMLElement.prototype, "scrollHeight", "get").mockReturnValue(2400);
  const memory = {
    scope: "owner:chat:doc:version",
    read: () => ({ wordOriginal: { x: 0, y: 0.5, zoom: 1, fit: false } }),
    patch: vi.fn(),
  };
  render(<SourceViewer {...props} memory={memory} />);
  const frame = frameLoad();
  await waitFor(() => expect(frame.style.visibility).toBe("visible"));
  await waitFor(() =>
    expect(
      screen.getByRole("region", { name: "Tài liệu Word gốc" }).scrollTop,
    ).toBe(1050),
  );
  expect(memory.patch).toHaveBeenCalledWith(
    expect.objectContaining({
      wordOriginal: expect.objectContaining({ y: 0.5, fit: false }),
    }),
  );
});

it("clears partially published styles before retrying a failed renderer", async () => {
  const renderOriginal = renderMock.getMockImplementation();
  renderMock.mockImplementationOnce(async (_bytes, body, styles) => {
    styles.innerHTML = "<style>.broken { color: red }</style>";
    body.innerHTML = "<p>Partially rendered</p>";
    throw new Error("Invalid drawing part");
  });
  renderMock.mockImplementation(renderOriginal);
  render(<SourceViewer {...props} />);
  const frame = frameLoad();
  await screen.findByRole("alert");
  fireEvent.click(screen.getByRole("button", { name: "Thử mở lại" }));
  await waitFor(() => expect(frame.style.visibility).toBe("visible"));
  expect(frame.contentDocument.querySelectorAll("#word-styles")).toHaveLength(
    1,
  );
  expect(
    frame.contentDocument.getElementById("word-styles").textContent,
  ).not.toContain("broken");
  expect(
    frame.contentDocument.querySelector(
      'meta[http-equiv="Content-Security-Policy"]',
    ),
  ).not.toBeNull();
});

it("includes the scaled page padding in the horizontal scroll area at 200 percent zoom", async () => {
  vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(640);
  render(<SourceViewer {...props} />);
  const frame = frameLoad();
  await waitFor(() => expect(frame.style.visibility).toBe("visible"));
  fireEvent.change(screen.getByRole("combobox", { name: "Thu phóng Word" }), {
    target: { value: "2" },
  });
  await waitFor(() => expect(frame.style.width).toBe("1684px"));
  expect(
    frame.contentDocument.querySelector(".sl-word-wrapper").style.zoom,
  ).toBe("2");
});
