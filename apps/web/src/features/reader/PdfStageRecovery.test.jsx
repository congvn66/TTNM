/** @vitest-environment jsdom */
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
const control = vi.hoisted(() => ({ load: vi.fn(), getDocument: vi.fn(), failPage: null }));
vi.mock("./documentBytes.js", () => ({ loadDocumentBytes: control.load }));
vi.mock("pdfjs-dist", () => ({ GlobalWorkerOptions: {}, getDocument: control.getDocument }));
import { PdfStage } from "./PdfStage.jsx";
import { readerMemory, clearReaderMemory } from "./readerMemory.js";
const report = { id: "doc", sessionId: "s", version_id: "v1", page_count: 2, file_name: "Sample.pdf" };
beforeEach(() => {
  control.failPage = null;
  control.load.mockReset().mockResolvedValue(new Uint8Array([1]));
  control.getDocument.mockReset().mockImplementation(() => ({ promise: Promise.resolve({ numPages: 2, getPage: async (number) => {
    if (control.failPage === number) throw new Error("PDF page could not be rendered");
    return { getViewport: ({ scale }) => ({ width: 600 * scale, height: 800 * scale, transform: [scale, 0, 0, scale, 0, 0] }),
      getTextContent: async () => ({ items: [] }), render: () => ({ promise: Promise.resolve(), cancel: vi.fn() }) };
  } }), destroy: vi.fn() }));
  Element.prototype.scrollTo = vi.fn(function (position) { if (position.top !== undefined) this.scrollTop = position.top; if (position.left !== undefined) this.scrollLeft = position.left; });
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue({});
  for (const [key, value] of Object.entries({ clientWidth: 648, clientHeight: 500, scrollWidth: 1000, scrollHeight: 1500 })) vi.spyOn(HTMLElement.prototype, key, "get").mockReturnValue(value);
});
afterEach(() => { cleanup(); clearReaderMemory(); vi.restoreAllMocks(); });
it("offers a local retry for a failed PDF download, preserves the chat and hides technical URL details", async () => {
  control.load.mockRejectedValueOnce(new Error("Network error: https://private.invalid/file?token=secret"));
  render(<><textarea aria-label="Chat draft" defaultValue="Nháp còn nguyên" /><PdfStage report={report} /></>);
  const error = await screen.findByRole("alert");
  expect(error.textContent).toContain("Chưa mở được tài liệu");
  expect(error.textContent).not.toContain("private.invalid");
  fireEvent.click(screen.getByRole("button", { name: "Thử lại" }));
  await screen.findByRole("button", { name: "Vừa trang, đang 100%" });
  await waitFor(() => expect(document.querySelector(".rd-page canvas").dataset.renderedPage).toBe("1"));
  expect(screen.queryByRole("alert")).toBeNull();
  expect(screen.getByLabelText("Chat draft").value).toBe("Nháp còn nguyên");
  expect(control.load.mock.calls[1][1].force).toBe(true);
  expect(control.load.mock.calls[0][1].signal.aborted).toBe(true);
  expect(document.activeElement).toBe(screen.getByRole("region", { name: "Trang báo cáo" }));
});
it("retries the intended PDF page and zoom after a render error", async () => {
  const memory = readerMemory("a", report);
  render(<PdfStage report={report} memory={memory} />);
  await screen.findByRole("button", { name: "Vừa trang, đang 100%" });
  fireEvent.click(screen.getByRole("button", { name: "Phóng to" }));
  await screen.findByRole("button", { name: "Vừa trang, đang 115%" });
  control.failPage = 2;
  fireEvent.click(screen.getByRole("button", { name: "Trang 2" }));
  await screen.findByRole("alert");
  expect(document.querySelector(".rd-page").getAttribute("aria-hidden")).toBe("true");
  control.failPage = null;
  fireEvent.click(screen.getByRole("button", { name: "Thử lại" }));
  await waitFor(() => expect(document.querySelector(".rd-page canvas").dataset.renderedPage).toBe("2"));
  expect(screen.getByRole("button", { name: "Vừa trang, đang 115%" })).toBeTruthy();
  expect(screen.getByRole("button", { name: "Trang 2" }).getAttribute("aria-current")).toBe("page");
  expect(memory.read().pdf).toMatchObject({ page: 2, scale: 1.15, autoFit: false });
});
it("restores the current scroll position when reopening after a same-page error", async () => {
  const memory = readerMemory("a", report);
  render(<PdfStage report={report} memory={memory} />);
  await waitFor(() => expect(document.querySelector(".rd-page canvas").dataset.renderedPage).toBe("1"));
  const viewport = document.querySelector(".rd-scroll"); viewport.scrollTop = 400; viewport.scrollLeft = 100; fireEvent.scroll(viewport);
  control.failPage = 1;
  fireEvent.click(screen.getByRole("button", { name: "Phóng to" }));
  await screen.findByRole("alert"); control.failPage = null;
  fireEvent.click(screen.getByRole("button", { name: "Thử lại" }));
  await waitFor(() => expect(document.querySelector(".rd-page canvas").dataset.renderedPage).toBe("1"));
  // Canvas metadata is written before React commits renderedPage and its
  // layout restoration. Assert the completed view, rather than that gap.
  await waitFor(() => {
    expect(document.querySelector(".rd-page").getAttribute("aria-hidden")).toBeNull();
    expect(document.querySelector(".rd-scroll").scrollTop).toBe(400);
    expect(document.querySelector(".rd-scroll").scrollLeft).toBeCloseTo(100, 5);
  });
});
it("ignores a late PDF request after switching to a different report", async () => {
  let finish;
  control.load.mockImplementationOnce(() => new Promise((resolve) => { finish = resolve; }));
  const mounted = render(<PdfStage report={report} />);
  await waitFor(() => expect(finish).toBeTypeOf("function"));
  mounted.rerender(<PdfStage report={{ ...report, id: "other" }} />);
  await waitFor(() => expect(document.querySelector(".rd-page canvas").dataset.renderedPage).toBe("1"));
  await act(async () => finish(new Uint8Array([99])));
  expect(control.load.mock.calls[0][1].signal.aborted).toBe(true);
  expect(control.getDocument).toHaveBeenCalledTimes(1);
  expect(screen.queryByRole("alert")).toBeNull();
});
