import { API } from "../../shared/api/client.js";

// Private, bounded memory cache. Never persisted to browser storage or a service worker.
const MAX_BYTES = 48 * 1024 * 1024;
const MAX_FILES = 4;
const TTL_MS = 60_000;
const entries = new Map();
let epoch = 0;

export function clearDocumentBytes() {
  epoch += 1;
  entries.clear();
}

if (typeof window !== "undefined") {
  window.addEventListener("sourcelens:identity-changed", clearDocumentBytes);
  window.addEventListener("sourcelens:document-deleted", clearDocumentBytes);
  if (typeof BroadcastChannel !== "undefined") {
    const channel = new BroadcastChannel("sourcelens-session-events");
    channel.onmessage = (event) => {
      if (["identity", "document-deleted"].includes(event.data?.type)) clearDocumentBytes();
    };
  }
}

export async function loadDocumentBytes(report, { signal } = {}) {
  const url = new URL(report.file_url || `/api/v1/sessions/${report.sessionId}/documents/${report.id}/file`, API).toString();
  const key = `${url}:${report.version_id ?? report.id}:${report.sha256 ?? ""}`;
  const cached = entries.get(key);
  if (cached && Date.now() - cached.at < TTL_MS) {
    entries.delete(key);
    entries.set(key, cached);
    // PDF.js transfers ownership of this buffer to its worker; keep the cache's copy intact.
    return cached.bytes.slice(0);
  }
  entries.delete(key);
  const requestEpoch = epoch;
  const response = await fetch(url, { credentials: "include", signal });
  if (response.status === 401) {
    clearDocumentBytes();
    window.dispatchEvent(new CustomEvent("sourcelens:auth-required"));
  }
  if (!response.ok) throw new Error(`Không mở được tài liệu (${response.status}). Hãy thử lại.`);
  const bytes = await response.arrayBuffer();
  signal?.throwIfAborted();
  if (requestEpoch !== epoch) throw new DOMException("Identity changed", "AbortError");
  if (bytes.byteLength <= MAX_BYTES) {
    entries.set(key, { bytes, at: Date.now() });
    let total = [...entries.values()].reduce((sum, item) => sum + item.bytes.byteLength, 0);
    while (entries.size > MAX_FILES || total > MAX_BYTES) {
      const oldest = entries.keys().next().value;
      total -= entries.get(oldest).bytes.byteLength;
      entries.delete(oldest);
    }
  }
  return bytes.slice(0);
}
