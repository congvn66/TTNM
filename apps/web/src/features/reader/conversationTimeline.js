/** Preserve server message order and insert pending/failed requests at their original time. */
export function conversationTimeline(notes = [], pending = []) {
  const timeline = notes.map((note) => ({ kind: "note", id: `note-${note.id}`, note,
    time: Date.parse(note.question?.created_at ?? note.reply?.created_at ?? "") }));
  for (const item of [...pending].sort((a, b) => (a.startedAt ?? a.at ?? 0) - (b.startedAt ?? b.at ?? 0))) {
    const time = item.startedAt ?? item.at ?? Date.now();
    const entry = { kind: "pending", id: `pending-${item.id}`, item, time };
    const next = timeline.findIndex((candidate) => Number.isFinite(candidate.time) && candidate.time > time);
    if (next < 0) timeline.push(entry); else timeline.splice(next, 0, entry);
  }
  return timeline;
}
