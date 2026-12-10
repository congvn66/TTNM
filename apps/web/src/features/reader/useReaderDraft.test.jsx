/** @vitest-environment jsdom */
import { act, cleanup, renderHook } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";
import { useReaderDraft } from "./useReaderDraft.js";
import { readerMemory } from "./readerMemory.js";
import { clearQueryCache } from "../../shared/api/queryCache.js";
const report = { id: "doc", sessionId: "s" };
afterEach(() => { cleanup(); clearQueryCache(); });
it("restores a draft after leaving the reader route and keeps cleared submissions cleared", () => {
  const first = renderHook(() => useReaderDraft(report, "a"));
  act(() => first.result.current.setQuestion("Câu hỏi chưa gửi")); first.unmount();
  const returned = renderHook(() => useReaderDraft(report, "a"));
  expect(returned.result.current.question).toBe("Câu hỏi chưa gửi");
  act(() => returned.result.current.setQuestion("")); returned.unmount();
  const again = renderHook(() => useReaderDraft(report, "a"));
  expect(again.result.current.question).toBe("");
});
it("does not copy the new document's draft into the old one during cleanup", () => {
  const hook = renderHook(({ document }) => useReaderDraft(document, "a"), { initialProps: { document: report } });
  act(() => hook.result.current.setQuestion("A draft"));
  const second = { id: "doc2", sessionId: "s" }; hook.rerender({ document: second });
  expect(hook.result.current.question).toBe("");
  act(() => hook.result.current.setQuestion("B draft"));
  expect(readerMemory("a", report).read().draft).toBe("A draft");
  hook.rerender({ document: report }); expect(hook.result.current.question).toBe("A draft");
  expect(readerMemory("a", second).read().draft).toBe("B draft");
});
it("logout/cache clear rejects an old unmount flush and the next account sees no draft", () => {
  const hook = renderHook(() => useReaderDraft(report, "a"));
  act(() => hook.result.current.setQuestion("private A"));
  clearQueryCache(); hook.unmount();
  const other = renderHook(() => useReaderDraft(report, "b"));
  expect(other.result.current.question).toBe("");
  expect(readerMemory("a", report).read()).toEqual({});
});
