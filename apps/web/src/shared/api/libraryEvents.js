import { invalidateQueries } from "./queryCache.js";

const EVENT = "sourcelens:library-changed";
const CHANNEL = "sourcelens-session-events";

export function notifyLibraryChange(ownerId) {
  const detail = { type: "library-changed", ownerId };
  invalidateQueries(["account", ownerId]);
  window.dispatchEvent(new CustomEvent(EVENT, { detail }));
  try { const channel = new BroadcastChannel(CHANNEL); channel.postMessage(detail); channel.close(); } catch { /* optional cross-tab updates */ }
}

export function onLibraryChange(ownerId, refresh) {
  const receive = (detail) => {
    if (detail?.type !== "library-changed" || detail.ownerId !== ownerId) return;
    invalidateQueries(["account", ownerId]);
    refresh();
  };
  const local = (event) => receive(event.detail);
  window.addEventListener(EVENT, local);
  let channel;
  try { channel = new BroadcastChannel(CHANNEL); channel.onmessage = (event) => receive(event.data); } catch { /* polling remains available */ }
  return () => { window.removeEventListener(EVENT, local); channel?.close(); };
}
