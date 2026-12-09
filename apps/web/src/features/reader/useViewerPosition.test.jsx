/** @vitest-environment jsdom */
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { useRef } from "react";
import { clearReaderMemory, readerMemory } from "./readerMemory.js";
import { restoreScrollPosition, scrollPosition, useViewerPosition } from "./useViewerPosition.js";
let visible;
let resized;
beforeEach(() => {
  visible = true;
  vi.stubGlobal("ResizeObserver", class { constructor(callback) { resized = callback; } observe() {} disconnect() {} });
  for (const [name, value] of Object.entries({ clientWidth: 200, clientHeight: 100, scrollWidth: 600, scrollHeight: 900 }))
    vi.spyOn(HTMLElement.prototype, name, "get").mockImplementation(() => name.startsWith("client") && !visible ? 0 : value);
});
afterEach(() => { cleanup(); clearReaderMemory(); vi.restoreAllMocks(); vi.unstubAllGlobals(); });
function View({ memory, ready = true, priority = false }) {
  const scrollRef = useRef(null);
  const initial = useRef(memory.read().pdf).current;
  const view = useViewerPosition({ memory, kind: "pdf", initial, scrollRef, ready, priority,
    capture: (node) => ({ page: 2, scale: 1.75, autoFit: false, ...scrollPosition(node) }),
    restore: restoreScrollPosition,
  });
  return <div data-testid="viewport" ref={scrollRef} onScroll={view.onScroll} />;
}
it("waits for ready, restores normalized position, then flushes the latest scroll on unmount", () => {
  const memory = readerMemory("a", { id: "doc" });
  memory.patch({ draft: "kept", pdf: { page: 2, scale: 1.75, x: .25, y: .5 } });
  const mounted = render(<View memory={memory} ready={false} />);
  const node = screen.getByTestId("viewport"); expect(node.scrollTop).toBe(0);
  mounted.rerender(<View memory={memory} />);
  expect(node.scrollLeft).toBe(100); expect(node.scrollTop).toBe(400);
  node.scrollTop = 600; fireEvent.scroll(node); mounted.unmount();
  expect(memory.read().pdf).toEqual({ page: 2, scale: 1.75, autoFit: false, x: .25, y: .75 });
  expect(memory.read().draft).toBe("kept");
});
it("does not overwrite a hidden mobile panel, and restores when it becomes visible", () => {
  const memory = readerMemory("a", { id: "doc" });
  memory.patch({ pdf: { page: 2, scale: 1.5, x: .5, y: .75 } });
  visible = false; const mounted = render(<View memory={memory} />);
  const node = screen.getByTestId("viewport"); fireEvent.scroll(node);
  expect(memory.read().pdf.y).toBe(.75);
  visible = true; act(() => resized()); expect(node.scrollTop).toBe(600);
  visible = false; mounted.unmount(); expect(memory.read().pdf.y).toBe(.75);
});
it("gives a new citation priority and refuses old writers after identity invalidation", () => {
  const memory = readerMemory("a", { id: "doc" });
  memory.patch({ pdf: { page: 2, scale: 1.5, x: 1, y: 1 } });
  const mounted = render(<View memory={memory} priority />);
  const node = screen.getByTestId("viewport"); expect(node.scrollTop).toBe(0);
  clearReaderMemory(); node.scrollTop = 400; mounted.unmount();
  expect(readerMemory("a", { id: "doc" }).read()).toEqual({});
});
it("clamps invalid scroll fractions and a non-scrollable view", () => {
  const node = { scrollWidth: 100, clientWidth: 100, scrollHeight: 500, clientHeight: 100 };
  restoreScrollPosition(node, { x: Infinity, y: 10 });
  expect(node.scrollLeft).toBe(0); expect(node.scrollTop).toBe(400);
  expect(scrollPosition(node)).toEqual({ x: 0, y: 1 });
});
