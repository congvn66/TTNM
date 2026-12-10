import { describe, expect, it } from "vitest";
import { conversationTimeline } from "./conversationTimeline.js";

describe("conversationTimeline", () => {
  it("puts a failed earlier request before newer answers without reordering server notes", () => {
    const notes = [
      { id: "first", question: { created_at: "2026-12-08T10:00:00Z" } },
      { id: "last", question: { created_at: "2026-12-08T10:02:00Z" } },
    ];
    const pending = [{ id: "failed", status: "failed", at: Date.parse("2026-12-08T10:01:00Z") }];
    expect(conversationTimeline(notes, pending).map((item) => item.id)).toEqual(["note-first", "pending-failed", "note-last"]);
  });
  it("keeps fresh outgoing requests visible after undated compatibility messages", () => {
    expect(conversationTimeline([{ id: "old" }], [{ id: "new", startedAt: 1 }]).map((item) => item.id)).toEqual(["note-old", "pending-new"]);
  });
});
