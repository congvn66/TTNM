/** @vitest-environment jsdom */
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
vi.mock("./documentBytes.js", () => ({ loadDocumentBytes: vi.fn().mockResolvedValue(new Uint8Array([1])) }));
const control = vi.hoisted(() => ({ holdPage: null, waiting: [] }));
vi.mock("pdfjs-dist", () => ({ GlobalWorkerOptions: {}, getDocument: () => ({
  promise: Promise.resolve({ numPages: 3, getPage: async (number) => {
    if (control.holdPage === number) await new Promise((resolve) => control.waiting.push(resolve));
    return { getViewport: ({ scale }) => ({ width: 600 * scale, height: 800 * scale, transform: [scale, 0, 0, scale, 0, 0] }), getTextContent: async () => ({ items: [] }), render: () => ({ promise: Promise.resolve(), cancel: vi.fn() }) };
  } }), destroy: vi.fn()
}) }));
import { PdfStage } from "./PdfStage.jsx";
import { clearReaderMemory, readerMemory } from "./readerMemory.js";
const report = { id: "doc", sessionId: "s", version_id: "v1", file_name: "Sample.pdf", page_count: 3 };
beforeEach(() => {
  control.holdPage = null; control.waiting = [];
  Element.prototype.scrollTo = vi.fn();
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue({});
  vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(648);
  vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockReturnValue(500);
});
afterEach(() => { cleanup(); clearReaderMemory(); vi.restoreAllMocks(); });
it("reopens the last PDF page and manual zoom rather than resetting to page 1", async () => {
  const memory = readerMemory("a", report);
  const first = render(<PdfStage report={report} memory={memory} />);
  await screen.findByRole("button", { name: "Vừa trang, đang 100%" });
  fireEvent.click(screen.getByRole("button", { name: "Trang 3" }));
  fireEvent.click(screen.getByRole("button", { name: "Phóng to" }));
  await screen.findByRole("button", { name: "Vừa trang, đang 115%" });
  await waitFor(() => expect(document.querySelector(".rd-page canvas").dataset.renderedPage).toBe("3"));
  await waitFor(() => expect(memory.read().pdf?.scale).toBe(1.15));
  first.unmount();
  expect(memory.read().pdf).toMatchObject({ page: 3, scale: 1.15, autoFit: false });
  render(<PdfStage report={report} memory={memory} />);
  await screen.findByRole("button", { name: "Vừa trang, đang 115%" });
  await waitFor(() => expect(document.querySelector(".rd-page canvas").dataset.renderedPage).toBe("3"));
  expect(screen.getByRole("button", { name: "Trang 3" }).getAttribute("aria-current")).toBe("page");
});
it("clamps stale page/zoom and isolates a new document version", async () => {
  const memory = readerMemory("a", report);
  memory.patch({ pdf: { page: 999, scale: 9, autoFit: false } });
  const mounted = render(<PdfStage report={report} memory={memory} />);
  await screen.findByRole("button", { name: "Vừa trang, đang 300%" });
  await waitFor(() => expect(document.querySelector(".rd-page canvas").dataset.renderedPage).toBe("3"));
  mounted.unmount();
  const next = { ...report, version_id: "v2" };
  render(<PdfStage report={next} memory={readerMemory("a", next)} />);
  await screen.findByRole("button", { name: "Vừa trang, đang 100%" });
  expect(screen.getByRole("button", { name: "Trang 1" }).getAttribute("aria-current")).toBe("page");
});

it("does not let a delayed automatic fit overwrite a manual zoom on a newly selected page", async () => {
  const memory = readerMemory("a", report);
  render(<PdfStage report={report} memory={memory} />);
  await screen.findByRole("button", { name: "Vừa trang, đang 100%" });
  control.holdPage = 3;
  fireEvent.click(screen.getByRole("button", { name: "Trang 3" }));
  await waitFor(() => expect(control.waiting.length).toBeGreaterThan(0));
  fireEvent.click(screen.getByRole("button", { name: "Phóng to" }));
  control.holdPage = null;
  await act(async () => { for (const resolve of control.waiting.splice(0)) resolve(); });
  await waitFor(() => expect(memory.read().pdf).toMatchObject({ page: 3, scale: 1.15, autoFit: false }));
  expect(screen.getByRole("button", { name: "Vừa trang, đang 115%" })).toBeTruthy();
});
