/** @vitest-environment jsdom */
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
vi.mock("./documentBytes.js", () => ({ loadDocumentBytes: vi.fn().mockResolvedValue(new Uint8Array([1])) }));
vi.mock("pdfjs-dist", () => ({ GlobalWorkerOptions: {}, getDocument: () => ({
  promise: Promise.resolve({ numPages: 2, getPage: async () => ({ getViewport: ({ scale }) => ({ width: 600 * scale, height: 800 * scale, transform: [scale, 0, 0, scale, 0, 0] }), getTextContent: async () => ({ items: [] }), render: () => ({ promise: Promise.resolve(), cancel: vi.fn() }) }) }), destroy: vi.fn()
}) }));
import { PdfStage } from "./PdfStage.jsx";
const report = { id: "doc", sessionId: "s", file_name: "Sample.pdf", page_count: 2 };
beforeEach(() => { Element.prototype.scrollTo = vi.fn(); vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue({}); });
afterEach(() => { cleanup(); vi.restoreAllMocks(); });
async function ready({ hidden = false } = {}) {
  const clear = vi.fn();
  render(<><button>Control outside PDF</button><div hidden={hidden}><PdfStage report={report} onClearFocus={clear} /></div></>);
  await waitFor(() => expect(screen.getByRole("button", { name: "Trang sau", hidden }).disabled).toBe(false));
  return { clear, section: document.querySelector(".rd-stage") };
}
it("does not navigate the PDF from controls in another panel", async () => {
  await ready(); fireEvent.keyDown(screen.getByRole("button", { name: "Control outside PDF" }), { key: "ArrowRight" });
  expect(screen.getByRole("button", { name: "Trang 1" }).getAttribute("aria-current")).toBe("page");
});
it("does not clear a citation when Escape belongs to another panel", async () => {
  const { clear } = await ready();
  fireEvent.keyDown(screen.getByRole("button", { name: "Control outside PDF" }), { key: "Escape" });
  expect(clear).not.toHaveBeenCalled();
});
it("retains page navigation when the document itself has focus", async () => {
  const { section } = await ready(); fireEvent.keyDown(section, { key: "ArrowRight" });
  expect(screen.getByRole("button", { name: "Trang 2" }).getAttribute("aria-current")).toBe("page");
});
it("leaves Escape to a nested control that already handled it", async () => {
  const { clear, section } = await ready();
  section.addEventListener("keydown", (event) => event.preventDefault());
  fireEvent.keyDown(section, { key: "Escape" }); expect(clear).not.toHaveBeenCalled();
});
