// Temporary interface state only. Originals, evidence and answers stay in their existing stores.
export const READER_MEMORY_TTL = 10 * 60 * 1000;
const MAX_VIEWS = 30;
const entries = new Map();
const deleted = new Map();
let epoch = 0;

export function clearReaderMemory() { epoch += 1; entries.clear(); deleted.clear(); }
export function forgetReaderDocument(id) {
  if (!id) return;
  deleted.set(id, (deleted.get(id) ?? 0) + 1);
  for (const [key, entry] of entries) if (entry.documentId === id) entries.delete(key);
}

export function readerMemory(owner, report) {
  const scope = JSON.stringify([owner || "anonymous", report?.sessionId ?? "", report?.id ?? "", report?.version_id ?? report?.document_version_id ?? ""]);
  const createdIn = epoch;
  const generation = deleted.get(report?.id) ?? 0;
  const valid = () => Boolean(report?.id) && epoch === createdIn && (deleted.get(report.id) ?? 0) === generation;
  const read = () => {
    if (!valid()) return {};
    const entry = entries.get(scope);
    if (!entry) return {};
    if (Date.now() - entry.at >= READER_MEMORY_TTL) { entries.delete(scope); return {}; }
    entries.delete(scope); entries.set(scope, entry);
    return structuredClone(entry.value);
  };
  return { scope, read, patch(value) {
    if (!valid()) return false;
    const patch = Object.fromEntries(Object.entries(value).filter(([key]) => ["draft", "chat", "pdf", "nativeText", "wordOriginal", "workbook"].includes(key)));
    const previous = read();
    entries.delete(scope);
    entries.set(scope, { documentId: report.id, at: Date.now(), value: structuredClone({ ...previous, ...patch }) });
    while (entries.size > MAX_VIEWS) entries.delete(entries.keys().next().value);
    return true;
  } };
}

const identityChanged = () => clearReaderMemory();
const documentDeleted = (event) => forgetReaderDocument(event.detail?.documentId ?? event.detail?.document_id);
let channel;
if (typeof window !== "undefined") {
  window.addEventListener("sourcelens:identity-changed", identityChanged);
  window.addEventListener("sourcelens:cache-cleared", identityChanged);
  window.addEventListener("sourcelens:document-deleted", documentDeleted);
  if (typeof BroadcastChannel !== "undefined") {
    channel = new BroadcastChannel("sourcelens-session-events");
    channel.onmessage = ({ data }) => {
      if (data?.type === "identity") clearReaderMemory();
      if (data?.type === "document-deleted") forgetReaderDocument(data.documentId ?? data.document_id);
    };
  }
}
if (import.meta.hot) import.meta.hot.dispose(() => {
  window.removeEventListener("sourcelens:identity-changed", identityChanged);
  window.removeEventListener("sourcelens:cache-cleared", identityChanged);
  window.removeEventListener("sourcelens:document-deleted", documentDeleted);
  channel?.close(); clearReaderMemory();
});
