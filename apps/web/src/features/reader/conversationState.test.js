import { expect, it } from "vitest";
import { conversationPageUrl, historyState, mergeHistory } from "./conversationState.js";

const msg = (id, sequence_no, revision_no = 1, body = id) => ({ id, sequence_no, body, answer_revisions: [{ revision_no }] });
it("prepending older pairs preserves the new-turn cursor and the newest answer revision", () => {
  const initial = mergeHistory(undefined, { messages: [msg("q2", 3), msg("a2", 4, 2, "corrected")], latest_sequence: 3, has_more: true, next_before_sequence: 3, conversation_revision: "r2" });
  expect(initial.has_more).toBe(true);
  const result = mergeHistory(initial, { messages: [msg("q1", 1), msg("a1", 2), msg("a2", 4, 1, "outdated")], has_more: false, latest_sequence: 1, conversation_revision: "r1" }, "older");
  expect(result.messages.map((m) => m.id)).toEqual(["q1", "a1", "q2", "a2"]);
  expect(result.messages.at(-1).body).toBe("corrected");
  expect(result.latest_sequence).toBe(3);
  expect(result.conversation_revision).toBe("r2");
  expect(result.has_more).toBe(false);
});
it("refreshing an edited old answer does not rewind or skip the forward backlog", () => {
  const initial = mergeHistory(undefined, { messages: [msg("q", 1), msg("a", 2)], latest_sequence: 1, conversation_revision: "v1" });
  const forward = mergeHistory(initial, { messages: [msg("q2", 3)], latest_sequence: 3, has_more: true, conversation_revision: "v2" }, "newer");
  const refreshed = mergeHistory(forward, { messages: [msg("a", 2, 2)], latest_sequence: 10, has_more: false }, "refresh");
  expect(refreshed.latest_sequence).toBe(3);
  expect(refreshed.has_more_newer).toBe(true);
  expect(refreshed.messages[1].answer_revisions[0].revision_no).toBe(2);
});
it("normalizes legacy memory cache and bounds/encodes watch ids", () => {
  expect(historyState([msg("q", 1)]).messages).toHaveLength(1);
  const url = new URL(conversationPageUrl({ sessionId: "s", id: "doc" }, { after: 8, watch: ["same", "same", ...Array.from({ length: 25 }, (_, i) => `a-${i}`)] }), "http://localhost");
  expect(url.searchParams.get("after_sequence")).toBe("8");
  expect(url.searchParams.has("before_sequence")).toBe(false);
  expect(url.searchParams.getAll("watch_ids")).toHaveLength(20);
});

it("an initialized but not loaded state still requests the recent window first", () => {
  const empty = historyState(undefined);
  expect(historyState(empty).loaded).toBe(false);
  const ready = mergeHistory(empty, { messages: [msg("q", 99)], latest_sequence: 99, has_more: true, next_before_sequence: 99 });
  expect(ready.has_more).toBe(true);
  expect(ready.next_before_sequence).toBe(99);
});
