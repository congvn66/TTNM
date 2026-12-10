/** @vitest-environment jsdom */
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { ConversationViewport } from "./ConversationViewport.jsx";
import { clearReaderMemory, readerMemory } from "./readerMemory.js";
const entry = (id, status = "completed") => ({ id, kind: "note", note: { reply: { id: `a-${id}`, status } } });
const defaults = { loading: false, hasMore: false, loadingOlder: false, error: "", olderError: "", onRetry: async () => {}, onLoadOlder: async () => true };
function view(entries, overrides = {}) {
  return <ConversationViewport {...defaults} {...overrides} entries={entries}>{entries.map((e) => <div key={e.id} tabIndex={-1} data-turn-id={e.id}>{e.id}</div>)}</ConversationViewport>;
}
function scrollArea() {
  const node = screen.getByRole("region", { name: "Lịch sử hỏi đáp" });
  Object.defineProperties(node, { scrollHeight: { configurable: true, value: 2000 }, clientHeight: { configurable: true, value: 400 } });
  return node;
}
beforeEach(() => { Element.prototype.scrollTo = vi.fn(); });
afterEach(() => { cleanup(); clearReaderMemory(); vi.restoreAllMocks(); });
it("keeps existing content on failure and exposes a bounded retry state", async () => {
  let release;
  const retry = vi.fn(() => new Promise((resolve) => { release = resolve; }));
  render(view([entry("kept")], { error: "network", onRetry: retry }));
  expect(screen.getByText("kept")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Thử lại" }));
  expect(screen.getByRole("button", { name: "Đang thử lại…" }).disabled).toBe(true);
  expect(retry).toHaveBeenCalledTimes(1);
  await act(async () => release());
  expect(screen.getByRole("button", { name: "Thử lại" }).disabled).toBe(false);
});
it("shows a cold-load indicator, not an invented empty result", () => {
  render(view([], { loading: true }));
  expect(screen.getByText("Đang tải cuộc trò chuyện…")).toBeTruthy();
});
it("does not pull a reader down on completion and offers an explicit jump", () => {
  const rendered = render(view([entry("one", "processing")]));
  const node = scrollArea(); node.scrollTop = 100; fireEvent.scroll(node);
  rendered.rerender(view([entry("one")]));
  expect(node.scrollTo).not.toHaveBeenCalled();
  expect(screen.getByRole("button", { name: "Tin nhắn mới" })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Tin nhắn mới" }));
  expect(node.scrollTo).toHaveBeenCalledTimes(1);
  expect(screen.queryByRole("button", { name: "Tin nhắn mới" })).toBeNull();
});
it("prepending older history is not a new-answer event", () => {
  const rendered = render(view([entry("recent")]));
  const node = scrollArea(); node.scrollTop = 20; fireEvent.scroll(node);
  rendered.rerender(view([entry("old"), entry("recent")]));
  expect(node.scrollTo).not.toHaveBeenCalled();
  expect(screen.queryByRole("button", { name: "Tin nhắn mới" })).toBeNull();
});
it("shows a newly submitted question immediately at the end", () => {
  const rendered = render(view([entry("recent")]));
  const node = scrollArea(); node.scrollTop = 10; fireEvent.scroll(node);
  rendered.rerender(view([entry("recent"), { id: "sending", kind: "pending", item: { status: "asking" } }]));
  expect(node.scrollTo).toHaveBeenCalledWith(expect.objectContaining({ top: 2000 }));
});
it("keeps the visible message at the same offset when an older page arrives", async () => {
  let finish;
  const load = () => new Promise((resolve) => { finish = resolve; });
  const rendered = render(view([entry("anchor")], { hasMore: true, onLoadOlder: load }));
  const node = scrollArea(); node.scrollTop = 200;
  node.getBoundingClientRect = () => ({ top: 100, bottom: 500 });
  let top = 120;
  const card = screen.getByText("anchor"); card.getBoundingClientRect = () => ({ top, bottom: top + 100 });
  fireEvent.click(screen.getByRole("button", { name: "Xem tin nhắn trước" }));
  rendered.rerender(view([entry("anchor")], { hasMore: true, loadingOlder: true, onLoadOlder: load }));
  top = 420;
  rendered.rerender(view([entry("old"), entry("anchor")], { hasMore: false, onLoadOlder: load }));
  expect(node.scrollTop).toBe(500);
  expect(node.scrollTo).not.toHaveBeenCalled();
  await act(async () => finish(true));
});

it("the question index jumps to the real card and Enter gives that card focus", () => {
  const entries = [entry("first"), entry("second")].map((e) => ({ ...e, note: { ...e.note, question: { body: `Hỏi ${e.id}` } } }));
  render(view(entries));
  const node = scrollArea();
  const target = screen.getByText("second");
  Object.defineProperty(target, "offsetTop", { configurable: true, value: 740 });
  const rail = screen.getByRole("slider", { name: "Đi đến câu hỏi" });
  act(() => rail.focus()); fireEvent.keyDown(rail, { key: "End" });
  expect(node.scrollTo).toHaveBeenLastCalledWith(expect.objectContaining({ top: 728 }));
  fireEvent.keyDown(rail, { key: "Enter" });
  expect(document.activeElement).toBe(target);
});

it("normal scrolling updates the active question marker", () => {
  const entries = [entry("first"), entry("second"), entry("third")].map((e) => ({ ...e, note: { ...e.note, question: { body: `Hỏi ${e.id}` } } }));
  render(view(entries));
  [100, 400, 900].forEach((top, index) => Object.defineProperty(screen.getByText(entries[index].id), "offsetTop", { configurable: true, value: top }));
  const node = scrollArea(); node.scrollTop = 500; fireEvent.scroll(node);
  expect(screen.getByRole("slider").getAttribute("aria-valuenow")).toBe("2");
  node.scrollTop = 950; fireEvent.scroll(node);
  expect(screen.getByRole("slider").getAttribute("aria-valuenow")).toBe("3");
});

it("restores the saved question offset after a cold history load and flags messages received away", () => {
  const memory = readerMemory("a", { id: "doc", sessionId: "s" });
  memory.patch({ chat: { anchorId: "first", offset: -80, following: false, tailId: "old-tail" } });
  const rendered = render(view([], { memory, loading: true }));
  const node = scrollArea();
  const entries = [entry("first"), entry("new-tail")].map((e) => ({ ...e, note: { ...e.note, question: { body: e.id } } }));
  // Commit while loading, then restore when the response is complete.
  rendered.rerender(view(entries, { memory, loading: true }));
  Object.defineProperty(screen.getByText("first"), "offsetTop", { configurable: true, value: 400 });
  rendered.rerender(view(entries, { memory }));
  expect(node.scrollTop).toBe(480);
  expect(screen.getByRole("button", { name: "Tin nhắn mới" })).toBeTruthy();
});
it("flushes a visible scroll position on leaving, without overwriting the draft", () => {
  const memory = readerMemory("a", { id: "doc", sessionId: "s" }); memory.patch({ draft: "kept" });
  const entries = [{ ...entry("q"), note: { ...entry("q").note, question: { body: "A question" } } }];
  const rendered = render(view(entries, { memory })); const node = scrollArea();
  Object.defineProperty(screen.getByText("q"), "offsetTop", { configurable: true, value: 200 });
  node.scrollTop = 340; fireEvent.scroll(node); rendered.unmount();
  expect(memory.read().chat).toEqual(expect.objectContaining({ anchorId: "q", offset: -140 }));
  expect(memory.read().draft).toBe("kept");
});
