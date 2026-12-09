import { useCallback, useEffect, useId, useMemo, useRef, useState } from "react";
import { request } from "../../shared/api/client.js";
import { queryCache, queryClient } from "../../shared/api/queryCache.js";

export const READING_STALE_MS = 30_000;
export const READING_CACHE_ENTRIES = 12;
export const READING_CACHE_BYTES = 8 * 1024 * 1024;
const MAX_ENTRY_BYTES = 4 * 1024 * 1024;
const PREFIX = "reader-resource";
const EVENT = "sourcelens:reading-changed";
const CHANNEL = "sourcelens-session-events";
const inaccessible = (error) => [401, 403, 410].includes(error?.status)
  || (error?.status === 404 && ["DOCUMENT_NOT_FOUND", "SESSION_NOT_FOUND"].includes(error?.code));

export function reportResourceKey(kind, report, ownerId = "anonymous") {
  return [PREFIX, ownerId, report?.sessionId ?? "", report?.id ?? "", report?.version_id ?? report?.document_version_id ?? "",
    report?.extraction_run_id ?? "", report?.extraction_sha256 ?? report?.extraction_name ?? report?.representation_id ?? "",
    report?.numeric_evidence_count ?? "", report?.extraction_history?.length ?? 0, kind];
}
function validateResource(kind, value) {
  const valid = value && typeof value === "object" && (kind === "evidences" ? Array.isArray(value.evidences)
    : ["missing", "unavailable", "ready"].includes(value.status) && (value.status !== "ready" || (value.brief?.structured_answer && typeof value.brief.structured_answer === "object")));
  if (!valid) throw Object.assign(new Error("Dữ liệu nhận được chưa hợp lệ. Hãy thử tải lại."), { code: "INVALID_RESPONSE" });
  return value;
}
function freshData(key) {
  const state = queryClient.getQueryState(key);
  return state && !state.isInvalidated && Date.now() - state.dataUpdatedAt < READING_STALE_MS ? state.data : undefined;
}
export function pruneReadingCache() {
  const queries = queryClient.getQueryCache().findAll({ queryKey: [PREFIX] })
    .filter((query) => query.state.fetchStatus !== "fetching" && query.state.data !== undefined)
    .sort((a, b) => b.state.dataUpdatedAt - a.state.dataUpdatedAt);
  let count = 0, bytes = 0;
  for (const query of queries) {
    const size = new TextEncoder().encode(JSON.stringify(query.state.data)).byteLength;
    if (size > MAX_ENTRY_BYTES || bytes + size > READING_CACHE_BYTES || count >= READING_CACHE_ENTRIES) {
      queryClient.removeQueries({ queryKey: query.queryKey, exact: true });
    } else { count += 1; bytes += size; }
  }
  return { count, bytes };
}
const sameDocument = (key, detail) => key[1] === detail?.ownerId && key[2] === detail?.sessionId && key[3] === detail?.documentId;
function removeDocumentResources(detail) {
  queryClient.removeQueries({ predicate: (query) => query.queryKey[0] === PREFIX && sameDocument(query.queryKey, detail) });
}

/** A bounded, account/version-scoped GET view. Only an explicit load({generate:true}) can call AI. */
export function useReportResource(kind, report, ownerId = "anonymous") {
  const origin = useId();
  const serialized = JSON.stringify(reportResourceKey(kind, report, ownerId));
  const key = useMemo(() => JSON.parse(serialized), [serialized]);
  const enabled = Boolean(report?.id && report?.sessionId && report.extraction_status === "ready" && (report.source_format ?? "pdf") === "pdf");
  const endpoint = `/api/v1/sessions/${encodeURIComponent(report?.sessionId ?? "")}/documents/${encodeURIComponent(report?.id ?? "")}/${kind}`;
  const [state, setState] = useState(() => ({ scope: serialized, data: enabled ? freshData(key) : undefined, loading: enabled, error: null, revision: 0 }));
  const [invalidation, setInvalidation] = useState(0);
  const latest = useRef(null);
  const sequence = useRef(0);
  const mounted = useRef(false);
  const generation = useRef(null);
  const paused = useRef(false);
  if (latest.current?.scope !== serialized) paused.current = false;
  latest.current = { scope: serialized, enabled, state };

  const load = useCallback(async ({ force = false, generate = false } = {}) => {
    if (!enabled || !mounted.current || latest.current.scope !== serialized || !latest.current.enabled || (paused.current && !force)) return null;
    if (generate && kind !== "brief") return null;
    if (generation.current?.scope === serialized) {
      const running = generation.current;
      if (running.sequence === sequence.current) return running.promise;
      // A correction invalidated this view during the POST. Wait for that
      // single generation, then read its server state under the new intent.
      if (!running.recheck) running.recheck = running.promise.then(() => {
        if (!mounted.current || paused.current || latest.current.scope !== serialized || !latest.current.enabled) return null;
        return load({ force: true });
      });
      return running.recheck;
    }
    if (force) paused.current = false;
    const own = ++sequence.current;
    const current = () => mounted.current && !paused.current && latest.current.scope === serialized && latest.current.enabled && own === sequence.current;
    const run = async () => {
      setState((previous) => ({ scope: serialized, data: previous.scope === serialized ? previous.data : freshData(key), loading: true, error: null, revision: previous.scope === serialized ? previous.revision : 0 }));
      try {
        let value = await queryCache(key, async (signal) => validateResource(kind, await request(endpoint, { signal })), { staleTime: READING_STALE_MS, gcTime: 120_000, force });
        if (!current()) return null;
        if (generate && value?.status !== "ready") {
          value = validateResource(kind, await request(endpoint, { method: "POST" }));
          if (!current()) return null;
          queryClient.setQueryData(key, value);
        }
        if (current()) setState((previous) => ({ scope: serialized, data: value, loading: false, error: null, revision: (previous.scope === serialized ? previous.revision : 0) + 1 }));
        return value;
      } catch (error) {
        if (current() && error?.name !== "AbortError") {
          if (inaccessible(error)) removeDocumentResources({ ownerId, sessionId: key[2], documentId: key[3] });
          setState((previous) => ({ scope: serialized, data: inaccessible(error) ? undefined : previous.scope === serialized ? previous.data : undefined,
            loading: false, revision: previous.revision, error: { message: error.message, code: error.code, status: error.status, detail: error.detail, operation: generate ? "generate" : "read" } }));
        }
        return null;
      } finally {
        if (current()) setState((previous) => previous.scope === serialized ? { ...previous, loading: false } : previous);
        if (generation.current?.sequence === own) generation.current = null;
        pruneReadingCache();
      }
    };
    const promise = run();
    if (generate) generation.current = { scope: serialized, sequence: own, promise };
    return promise;
  }, [serialized, enabled, endpoint, key, kind, ownerId]);

  useEffect(() => { mounted.current = true; load(); return () => { mounted.current = false; sequence.current += 1; }; }, [load, invalidation]);
  useEffect(() => {
    const invalidate = (event) => {
      queryClient.removeQueries({ queryKey: [PREFIX] });
      sequence.current += 1;
      setState({ scope: serialized, data: undefined, loading: enabled, error: null, revision: 0 });
      paused.current = event?.detail?.reload === false;
      if (!paused.current) setInvalidation((value) => value + 1);
    };
    const deleted = (event) => {
      if (event.detail?.documentId !== key[3] || (event.detail?.sessionId && event.detail.sessionId !== key[2])) return;
      removeDocumentResources({ ownerId, sessionId: key[2], documentId: key[3] });
      sequence.current += 1; paused.current = true;
      setState({ scope: serialized, data: undefined, loading: false, error: { code: "DOCUMENT_NOT_FOUND", message: "Tài liệu không còn truy cập được." }, revision: 0 });
    };
    const changed = (detail) => {
      if (!sameDocument(key, detail) || detail.origin === origin) return;
      removeDocumentResources(detail);
      sequence.current += 1; setInvalidation((value) => value + 1);
    };
    const local = (event) => changed(event.detail);
    const refresh = () => { if (!document.hidden && navigator.onLine !== false) load(); };
    window.addEventListener("sourcelens:identity-changed", invalidate);
    window.addEventListener("sourcelens:cache-cleared", invalidate);
    window.addEventListener("sourcelens:document-deleted", deleted);
    window.addEventListener(EVENT, local);
    window.addEventListener("focus", refresh);
    let channel;
    try { channel = new BroadcastChannel(CHANNEL); channel.onmessage = (event) => {
      if (event.data?.type === "reading-changed") changed(event.data);
      if (event.data?.type === "document-deleted") deleted({ detail: event.data });
    }; } catch { /* local actions and explicit refresh remain available */ }
    return () => {
      window.removeEventListener("sourcelens:identity-changed", invalidate);
      window.removeEventListener("sourcelens:cache-cleared", invalidate);
      window.removeEventListener("sourcelens:document-deleted", deleted);
      window.removeEventListener(EVENT, local); window.removeEventListener("focus", refresh); channel?.close();
    };
  }, [serialized, key, ownerId, origin, enabled, load]);

  const update = useCallback((mapper) => {
    // A write to the old report can commit after navigation. Invalidate that
    // report without publishing its value into the newly selected report.
    const detail = { type: "reading-changed", ownerId, sessionId: key[2], documentId: key[3], origin };
    removeDocumentResources(detail);
    const announce = () => {
      window.dispatchEvent(new CustomEvent(EVENT, { detail }));
      try { const channel = new BroadcastChannel(CHANNEL); channel.postMessage(detail); channel.close(); } catch { /* optional other-tab refresh */ }
    };
    const current = latest.current;
    if (!mounted.current || paused.current || current.scope !== serialized || current.state.scope !== serialized || !current.state.data) { announce(); return false; }
    const data = mapper(current.state.data);
    if (!data || data === current.state.data) { announce(); return false; }
    sequence.current += 1;
    queryClient.setQueryData(key, data);
    setState((previous) => ({ ...previous, data, loading: false, error: null, revision: previous.revision + 1 }));
    announce(); pruneReadingCache();
    return true;
  }, [serialized, key, ownerId, origin]);
  const visible = !enabled ? { data: undefined, loading: false, error: null, revision: 0 } : state.scope === serialized ? state
    : { data: freshData(key), loading: true, error: null, revision: 0 };
  return { ...visible, scope: serialized, key: `${serialized}:${visible.data?.data_revision ?? ""}:${visible.revision}`, load, update };
}
