/** @vitest-environment jsdom */
import { createRef } from "react";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ReaderPanels } from "./ReaderPanels.jsx";
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });
function media(matches) {
  const listeners = new Set();
  const target = { matches, addEventListener: (_, fn) => listeners.add(fn), removeEventListener: (_, fn) => listeners.delete(fn) };
  vi.stubGlobal("matchMedia", () => target);
  return (next) => act(() => { target.matches = next; listeners.forEach((fn) => fn()); });
}
const panels = (scope = "a", ref = null) => <ReaderPanels ref={ref} scope={scope} document={<button>Trang 7</button>} conversation={<textarea aria-label="Bản nháp" defaultValue="" />} />;
it("keeps source and draft mounted when mobile tabs change and supports arrow keys", () => {
  media(true); render(panels());
  const source = screen.getByRole("button", { name: "Trang 7" });
  const chat = screen.getByRole("tab", { name: "Hỏi đáp" });
  fireEvent.keyDown(screen.getByRole("tab", { name: "Tài liệu" }), { key: "ArrowRight" });
  expect(document.activeElement).toBe(chat);
  expect(chat.getAttribute("aria-selected")).toBe("true");
  const draft = screen.getByRole("textbox", { name: "Bản nháp" });
  fireEvent.change(draft, { target: { value: "Câu hỏi chưa gửi" } });
  fireEvent.keyDown(chat, { key: "Home" });
  expect(screen.getByRole("button", { name: "Trang 7" })).toBe(source);
  fireEvent.click(chat);
  expect(screen.getByRole("textbox", { name: "Bản nháp" })).toBe(draft);
  expect(draft.value).toBe("Câu hỏi chưa gửi");
});
it("a citation opens the document panel and returns focus to the destination", () => {
  media(true); const ref = createRef(); render(panels("a", ref));
  fireEvent.click(screen.getByRole("tab", { name: "Hỏi đáp" }));
  act(() => ref.current.showDocument({ focus: true }));
  expect(screen.getByRole("tab", { name: "Tài liệu" }).getAttribute("aria-selected")).toBe("true");
  expect(document.activeElement).toBe(screen.getByRole("tabpanel", { name: "Tài liệu" }));
});
it("desktop displays both panes and resizing does not remount the draft", () => {
  const resize = media(false); render(panels());
  expect(screen.queryByRole("tablist")).toBeNull();
  const draft = screen.getByRole("textbox", { name: "Bản nháp" });
  expect(screen.getByRole("button", { name: "Trang 7" })).toBeTruthy();
  resize(true); fireEvent.click(screen.getByRole("tab", { name: "Hỏi đáp" }));
  expect(screen.getByRole("textbox", { name: "Bản nháp" })).toBe(draft);
  resize(false);
  expect(screen.getByRole("textbox", { name: "Bản nháp" })).toBe(draft);
});
it("changing a report selects its document tab immediately", () => {
  media(true); const rendered = render(panels());
  fireEvent.click(screen.getByRole("tab", { name: "Hỏi đáp" }));
  rendered.rerender(panels("b"));
  expect(screen.getByRole("tab", { name: "Tài liệu" }).getAttribute("aria-selected")).toBe("true");
});
