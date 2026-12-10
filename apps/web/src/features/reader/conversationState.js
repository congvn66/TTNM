/** Bounded server pages merged by identity/revision; no account-independent cache. */
export function historyState(value) {
  const data = Array.isArray(value) ? { messages: value } : value;
  return {
    messages: data?.messages ?? [], loaded: data?.loaded ?? Boolean(data),
    has_more: Boolean(data?.has_more), next_before_sequence: data?.next_before_sequence ?? null,
    latest_sequence: data?.latest_sequence ?? 0, conversation_revision: data?.conversation_revision ?? "",
    refresh_after_sequence: data?.refresh_after_sequence ?? null,
    refresh_target_sequence: data?.refresh_target_sequence ?? 0,
    refresh_revision: data?.refresh_revision ?? "", needs_refresh: Boolean(data?.needs_refresh),
    has_more_newer: Boolean(data?.has_more_newer),
  };
}

function revision(message) { return Number(message.answer_revisions?.[0]?.revision_no ?? 0); }
function prefer(incoming, current) {
  if (!current) return incoming;
  if (revision(incoming) !== revision(current)) return revision(incoming) > revision(current) ? incoming : current;
  const newer = Date.parse(incoming.updated_at ?? "");
  const older = Date.parse(current.updated_at ?? "");
  return Number.isFinite(newer) && Number.isFinite(older) && newer < older ? current : incoming;
}

export function mergeHistory(previous, page, mode = page?.direction ?? "recent") {
  const current = historyState(previous);
  const messages = new Map(current.messages.map((message) => [message.id, message]));
  for (const message of page?.messages ?? []) messages.set(message.id, prefer(message, messages.get(message.id)));
  const rows = [...messages.values()].sort((a, b) => {
    if (Number.isFinite(a.sequence_no) && Number.isFinite(b.sequence_no)) return a.sequence_no - b.sequence_no;
    const first = Date.parse(a.created_at ?? ""); const second = Date.parse(b.created_at ?? "");
    return Number.isFinite(first) && Number.isFinite(second) ? first - second : 0;
  });
  const result = { ...current, messages: rows, loaded: true };
  if (mode === "older" || !current.loaded) {
    result.has_more = Boolean(page.has_more);
    result.next_before_sequence = page.next_before_sequence ?? null;
  }
  if (mode !== "older" && mode !== "refresh") {
    result.latest_sequence = Math.max(current.latest_sequence, page?.latest_sequence ?? 0);
    result.conversation_revision = page.conversation_revision ?? current.conversation_revision;
    result.has_more_newer = mode === "newer" && Boolean(page.has_more);
  }
  return result;
}

export function oldestTurnSequence(messages) {
  const questions = messages.filter((message) => message.role === "user" && Number.isFinite(message.sequence_no));
  const candidates = questions.length ? questions : messages.filter((message) => Number.isFinite(message.sequence_no));
  return candidates.length ? Math.min(...candidates.map((message) => message.sequence_no)) : null;
}

export function conversationPageUrl(report, { before = null, after = null, watch = [], limit = 30 } = {}) {
  const params = new URLSearchParams({ document_id: report.id, limit: String(limit) });
  if (before !== null) params.set("before_sequence", String(before));
  if (after !== null) params.set("after_sequence", String(after));
  for (const id of [...new Set(watch.filter(Boolean))].slice(-20)) params.append("watch_ids", id);
  return `/api/v1/sessions/${report.sessionId}/messages?${params}`;
}
