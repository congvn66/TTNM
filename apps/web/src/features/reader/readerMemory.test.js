/** @vitest-environment jsdom */
import { afterEach, expect, it, vi } from "vitest";
import { clearReaderMemory, forgetReaderDocument, readerMemory, READER_MEMORY_TTL } from "./readerMemory.js";
const report = { id: "doc", sessionId: "s", version_id: "v1" };
afterEach(() => { clearReaderMemory(); vi.restoreAllMocks(); });
it("keeps draft and scroll independent and isolates owner, session, document and version", () => {
  const first = readerMemory("alice", report);
  first.patch({ draft: "Doanh thu?" }); first.patch({ chat: { anchorId: "q", offset: -50 } });
  expect(first.read()).toEqual({ draft: "Doanh thu?", chat: { anchorId: "q", offset: -50 } });
  for (const [owner, document] of [["bob", report], ["alice", { ...report, sessionId: "s2" }], ["alice", { ...report, id: "other" }], ["alice", { ...report, version_id: "v2" }]]) expect(readerMemory(owner, document).read()).toEqual({});
  const copy = first.read(); copy.chat.offset = 900;
  expect(first.read().chat.offset).toBe(-50);
});
it("does not let a stale callback repopulate state after logout or deletion", () => {
  const old = readerMemory("alice", report); old.patch({ draft: "private" });
  clearReaderMemory(); expect(old.patch({ draft: "late" })).toBe(false);
  const next = readerMemory("alice", report); next.patch({ draft: "new" });
  forgetReaderDocument("doc"); expect(next.patch({ draft: "late deleted" })).toBe(false);
  expect(readerMemory("alice", report).read()).toEqual({});
});
it("expires idle snapshots and bounds the LRU to 30 views", () => {
  let now = 1000; vi.spyOn(Date, "now").mockImplementation(() => now);
  const first = readerMemory("a", report); first.patch({ draft: "expire" });
  now += READER_MEMORY_TTL; expect(first.read()).toEqual({});
  for (let i = 0; i < 31; i += 1) readerMemory("a", { ...report, id: `d${i}` }).patch({ draft: String(i) });
  expect(readerMemory("a", { ...report, id: "d0" }).read()).toEqual({});
  expect(readerMemory("a", { ...report, id: "d30" }).read().draft).toBe("30");
});
it("listens to document deletion without discarding another document's draft", () => {
  const first = readerMemory("a", report), second = readerMemory("a", { ...report, id: "kept" });
  first.patch({ draft: "delete" }); second.patch({ draft: "kept" });
  window.dispatchEvent(new CustomEvent("sourcelens:document-deleted", { detail: { documentId: "doc" } }));
  expect(first.read()).toEqual({}); expect(second.read().draft).toBe("kept");
});
