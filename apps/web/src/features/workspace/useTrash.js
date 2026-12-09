import { useCallback, useEffect, useRef, useState } from "react";
import { request } from "../../shared/api/client.js";
import { notifyLibraryChange } from "../../shared/api/libraryEvents.js";

/** Each fetch/mutation belongs to one account; late responses cannot repopulate another account. */
export function useTrash(ownerId, { kind = "all", query = "" } = {}) {
  const identity = useRef(ownerId);
  identity.current = ownerId;
  const sequence = useRef(0);
  const controller = useRef(null);
  const mounted = useRef(true);
  const pending = useRef(new Set());
  const restored = useRef(new Set());
  const [state, setState] = useState({ ownerId, items: [], cursor: null, loading: true, error: "" });
  const [busy, setBusy] = useState([]);

  const load = useCallback(async (cursor = null) => {
    const ticket = ++sequence.current;
    controller.current?.abort();
    const abort = new AbortController();
    controller.current = abort;
    setState((current) => ({ ...current, loading: true, error: "" }));
    try {
      const params = new URLSearchParams({ kind, q: query, limit: "30", ...(cursor ? { cursor } : {}) });
      const result = await request(`/api/v1/trash?${params}`, { signal: abort.signal });
      if (mounted.current && identity.current === ownerId && sequence.current === ticket && !abort.signal.aborted) {
        setState((current) => ({ ownerId, items: [...new Map([...(cursor ? current.items : []), ...(result.items ?? []).filter((item) => !restored.current.has(`${ownerId}:${item.operation_id}`))].map((item) => [item.operation_id, item])).values()], cursor: result.next_cursor, loading: false, error: "" }));
      }
    } catch (error) {
      if (mounted.current && identity.current === ownerId && sequence.current === ticket && !abort.signal.aborted) {
        setState((current) => ({ ...current, loading: false, error: error.message || "Chưa tải được thùng rác. Hãy thử lại." }));
      }
    }
  }, [ownerId, kind, query]);

  useEffect(() => { mounted.current = true; setBusy([]); setState({ ownerId, items: [], cursor: null, loading: true, error: "" }); load(); return () => { mounted.current = false; ++sequence.current; controller.current?.abort(); }; }, [load]);
  const restore = useCallback(async (item, name) => {
    const key = `${ownerId}:${item.operation_id}`;
    if (pending.current.has(key)) return null;
    pending.current.add(key); setBusy((current) => [...current, item.operation_id]);
    try {
      const result = await request(`/api/v1/trash/${item.operation_id}/restore`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(name === undefined ? {} : { name }) });
      restored.current.add(key);
      if (identity.current === ownerId) {
        notifyLibraryChange(ownerId);
        if (mounted.current) setState((current) => ({ ...current, items: current.items.filter((entry) => entry.operation_id !== item.operation_id) }));
        return result;
      }
      return null;
    } finally {
      pending.current.delete(key);
      if (mounted.current && identity.current === ownerId) setBusy((current) => current.filter((id) => id !== item.operation_id));
    }
  }, [ownerId]);
  return { ...(state.ownerId === ownerId ? state : { items: [], cursor: null, loading: true, error: "" }), busy, restore, reload: () => load(), more: () => load(state.cursor) };
}
