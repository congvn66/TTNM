import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { request } from "../../shared/api/client.js";
import { usePolling } from "./usePolling.js";
import { queryCache, invalidateQueries } from "../../shared/api/queryCache.js";
import { directUploadCapability, directUploadPdf } from "../../shared/api/uploads.js";

import { onLibraryChange } from "../../shared/api/libraryEvents.js";

const SELECTED_KEY = "sourcelens-report-v2";
// Reports this tab uploaded or asked to read again: only their "ready" news is shown here.
const MINE_KEY = "sourcelens-my-uploads";
const MAX_BYTES = 100 * 1024 * 1024;
const SUPPORTED_DOCUMENT = /\.(pdf|md|markdown|docx|xlsx)$/i;
export const DEFAULT_PROJECT = "Báo cáo của tôi";
// The names the server gives an account's default project (config.DEFAULT_PROJECT_NAMES).
const DEFAULT_PROJECT_NAMES = [DEFAULT_PROJECT, "Workspace cá nhân"];
// How long an uploaded report is kept on screen while the list from the server does not show it yet.
const PENDING_MS = 120000;

function readStored(key) {
  try { return localStorage.getItem(key); } catch { return null; }
}
function writeStored(key, value) {
  try { if (value) localStorage.setItem(key, value); else localStorage.removeItem(key); } catch { /* private window */ }
}
function readMine() {
  try { return new Set(JSON.parse(sessionStorage.getItem(MINE_KEY) || "[]")); } catch { return new Set(); }
}

/** The open report in the address (?r=…), so a reload or a copied link opens it again. */
function readUrl() {
  try { return new URLSearchParams(window.location.search).get("r"); } catch { return null; }
}
function writeUrl(id) {
  try {
    const params = new URLSearchParams(window.location.search);
    if (id) params.set("r", id); else params.delete("r");
    const query = params.toString();
    window.history.replaceState(window.history.state, "", `${window.location.pathname}${query ? `?${query}` : ""}${window.location.hash}`);
  } catch { /* no history */ }
}

/** One report = one uploaded PDF. Sessions stay a backend detail. */
function flatten(sessions) {
  return sessions.flatMap((session) => (session.documents ?? []).map((document) => ({
    ...document,
    sessionId: session.id,
    sessionTitle: session.title,
    projectId: document.project_id ?? session.project_id ?? null,
  }))).sort((a, b) => String(b.created_at ?? "").localeCompare(String(a.created_at ?? "")));
}

export function isProcessing(report) {
  return ["queued", "processing"].includes(report?.extraction_status);
}

/** Where an upload goes: the open report's project, else the default "Báo cáo của tôi", else the oldest. */
export function uploadSession(sessions, selected) {
  if (selected?.sessionId) return sessions.find((session) => session.id === selected.sessionId) ?? null;
  return sessions.find((session) => session.title === DEFAULT_PROJECT)
    ?? [...sessions].sort((a, b) => String(a.created_at ?? "").localeCompare(String(b.created_at ?? "")))[0] ?? null;
}

function discardClientDocument(report) {
  const deletion = { type: "document-deleted", sessionId: report.sessionId, documentId: report.id };
  window.dispatchEvent(new CustomEvent("sourcelens:document-deleted", { detail: deletion }));
  if ("BroadcastChannel" in window) {
    try {
      const channel = new BroadcastChannel("sourcelens-session-events");
      channel.postMessage(deletion);
      channel.close();
    } catch { /* cross-tab cache clearing is best-effort */ }
  }
}

/**
 * The reports of the person using the app. `startGuest` is given when sign-in is in use:
 * then a visitor without a session has no reports, and the first upload makes them a guest.
 */
export function useReports({ user = null, startGuest = null, syncUrl = true } = {}) {
  const enabled = Boolean(user) || !startGuest;
  const [sessions, setSessions] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [selectedId, setSelectedIdState] = useState(() => (syncUrl && readUrl()) || readStored(SELECTED_KEY));
  const [uploading, setUploading] = useState(null);
  const uploadBusy = useRef(false);
  const [projectOverrides, setProjectOverrides] = useState({});
  // Uploaded here and not yet in the server's list: { id: { sessionId, document, at } }.
  const [pending, setPending] = useState({});
  // A report that was open and is gone (deleted elsewhere): its name, for one message.
  const [lost, setLost] = useState(null);
  const mine = useRef(readMine());
  const uploadingRef = useRef(null);
  uploadingRef.current = uploading;
  const loadSeq = useRef(0);
  const [loads, setLoads] = useState(0);

  const accountScope = user?.id ?? "public";
  useEffect(() => { setProjectOverrides({}); }, [accountScope]);
  const activeAccount = useRef(accountScope);
  activeAccount.current = accountScope;
  const [sessionsOwner, setSessionsOwner] = useState(accountScope);
  const load = useCallback(async ({ force = false } = {}) => {
    const seq = ++loadSeq.current;
    let list = await queryCache(["account", accountScope, "sessions"], async (signal) => {
      const result = await request("/api/v1/sessions", { signal });
      return result.sessions ?? [];
    }, { staleTime: 2000, gcTime: 600000, force });
    if (seq === loadSeq.current && activeAccount.current === accountScope) { setSessions(list); setSessionsOwner(accountScope); setLoads((count) => count + 1); }
    return list;
  }, [accountScope]);

  useEffect(() => {
    if (!enabled) {
      // Signed out: drop the list and any request still on its way, so no report of the account stays on screen.
      loadSeq.current += 1;
      setSessions([]); setSelectedIdState(null); setLoading(false); setPending({});
      return;
    }
    // Becoming a guest during an upload reloads the list behind the upload, not over it.
    if (!uploadingRef.current) setLoading(true);
    load().then(() => setError("")).catch((reason) => { if (reason?.name !== "AbortError") setError(reason.message); }).finally(() => setLoading(false));
  }, [load, enabled, user?.id]);

  useEffect(() => onLibraryChange(accountScope, () => load({ force: true }).catch(() => {})), [accountScope, load]);

  // "Thử lại" after a failed first load: ask again without reloading the page.
  const retry = useCallback(() => {
    setLoading(true);
    return load({ force: true }).then(() => setError("")).catch((reason) => { if (reason?.name !== "AbortError") setError(reason.message); }).finally(() => setLoading(false));
  }, [load]);

  const served = useMemo(() => flatten(sessionsOwner === accountScope ? sessions : []).map((report) => Object.hasOwn(projectOverrides, report.id)
    ? { ...report, projectId: projectOverrides[report.id] }
    : report), [sessions, sessionsOwner, accountScope, projectOverrides]);
  // A fresh upload stays in the list even when a slow or busy server leaves it out of one reply.
  const reports = useMemo(() => {
    const now = Date.now();
    const extra = Object.values(pending).filter((item) => item.accountScope === accountScope && now - item.at < PENDING_MS && !served.some((report) => report.id === item.document.id))
      .map((item) => {
        const session = sessions.find((entry) => entry.id === item.sessionId);
        return { ...item.document, sessionId: item.sessionId, sessionTitle: session?.title ?? "", projectId: projectOverrides[item.document.id] ?? item.document.project_id ?? session?.project_id ?? item.projectId ?? null };
      });
    return extra.length ? [...extra, ...served] : served;
  }, [served, pending, sessions, accountScope, projectOverrides]);
  useEffect(() => {
    // Forget pending uploads the server now lists.
    if (Object.keys(pending).some((id) => served.some((report) => report.id === id))) {
      setPending((current) => Object.fromEntries(Object.entries(current).filter(([id]) => !served.some((report) => report.id === id))));
    }
  }, [served]);

  // The open report, kept for one more reply when the server leaves it out once.
  const lastSelected = useRef(null);
  const lastSelectedOwner = useRef(accountScope);
  const addressId = useRef(syncUrl ? readUrl() : null);
  const missing = useRef(0);
  const found = reports.find((report) => report.id === selectedId) ?? null;
  if (found) { lastSelected.current = found; lastSelectedOwner.current = accountScope; }
  const selected = found ?? (selectedId && lastSelectedOwner.current === accountScope && lastSelected.current?.id === selectedId && missing.current < 2 ? lastSelected.current : null);
  const anyProcessing = reports.some(isProcessing);

  // Poll only while something is being read.
  usePolling(anyProcessing, () => load({ force: true }), 2000);

  const select = useCallback((id) => {
    setSelectedIdState(id);
    writeStored(SELECTED_KEY, id);
    if (syncUrl) writeUrl(id);
  }, [syncUrl]);
  // Keep the address in step with the report on screen, from the first load on.
  useEffect(() => { if (!loading && syncUrl) writeUrl(selected?.id ?? null); }, [selected?.id, loading, syncUrl]);

  // The open report is not in the list: ask once more, then say so and go home.
  useEffect(() => {
    if (loading || !selectedId || found) { missing.current = 0; return undefined; }
    missing.current += 1;
    if (missing.current < 2) {
      const timer = window.setTimeout(() => load().catch(() => {}), 1500);
      return () => window.clearTimeout(timer);
    }
    // Say so only for a report this visit showed, or one the address asked for.
    // A report remembered from an earlier visit (another account, a guest
    // session) that this account does not have is dropped quietly.
    const seen = lastSelected.current?.id === selectedId;
    if (seen || selectedId === addressId.current) setLost(seen ? lastSelected.current.file_name ?? "" : "");
    lastSelected.current = null;
    setSelectedIdState(null); writeStored(SELECTED_KEY, null); if (syncUrl) writeUrl(null);
    return undefined;
  }, [loads, loading, selectedId, Boolean(found)]);

  // An open report takes the upload into its own chat; from home it goes to the default project.
  const target = selected ? uploadSession(sessions, selected) : null;
  const uploadTarget = { sessionId: target?.id ?? null, title: target?.title ?? DEFAULT_PROJECT, many: sessions.length > 1 };

  const remember = useCallback((id) => {
    mine.current.add(id);
    try { sessionStorage.setItem(MINE_KEY, JSON.stringify([...mine.current].slice(-50))); } catch { /* storage blocked */ }
  }, []);
  const isMine = useCallback((id) => mine.current.has(id), []);

  /** `projectId` puts the report in that project (the sidebar's upload button on a project). */
  const upload = useCallback(async (file, { projectId: chosenProject = null, folderId = null } = {}) => {
    if (!file) return null;
    if (uploadBusy.current) throw new Error("Một tài liệu đang được tải lên. Hãy chờ hoàn tất trước khi chọn tệp tiếp theo.");
    if (file.size === 0) throw new Error("Tệp đang trống. Chọn một tài liệu có nội dung.");
    if (!SUPPORTED_DOCUMENT.test(file.name ?? "")) throw new Error("Chọn tệp PDF, Markdown, Word (.docx) hoặc Excel (.xlsx).");
    if (file.size > MAX_BYTES) throw new Error("Tệp lớn hơn 100 MB.");
    // Show upload progress immediately; the server validates the actual file bytes.
    uploadBusy.current = true;
    setUploading({ name: file.name, size: file.size, startedAt: new Date().toISOString(), project: uploadTarget.many ? uploadTarget.title : "" });
    try {
      if (!enabled) await startGuest();
      const ensureUploadSession = async () => {
        const current = await load();
        const existing = uploadSession(current, null);
        if (existing) return existing.id;
        const created = await request("/api/v1/sessions", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ title: DEFAULT_PROJECT }),
        });
        setSessions((items) => items.some((item) => item.id === created.session.id) ? items : [...items, created.session]);
        setSessionsOwner(accountScope);
        invalidateQueries(["account", accountScope, "sessions"]);
        return created.session.id;
      };
      let sessionId = enabled && !chosenProject ? uploadTarget.sessionId : null;
      let result = null;
      const capability = await directUploadCapability();
      if (capability?.enabled) {
        let projectId = chosenProject;
        if (!sessionId && !projectId) {
          const projects = await request("/api/v1/projects").then((body) => body.projects ?? []);
          projectId = projects.find((item) => DEFAULT_PROJECT_NAMES.includes(item.name))?.id ?? null;
          if (!projectId) sessionId = await ensureUploadSession();
        }
        if (!sessionId && !projectId) throw new Error("Chưa có dự án hoặc phiên để lưu tài liệu.");
        const createPath = sessionId ? `/api/v1/sessions/${sessionId}/uploads` : `/api/v1/projects/${projectId}/uploads`;
        result = await directUploadPdf(file, {
          createPath, target: folderId ? { folder_id: folderId } : {},
          onProgress: (progress) => setUploading((current) => current && ({ ...current, ...progress })),
        });
        sessionId = result.session_id ?? sessionId;
      } else {
        const form = new FormData();
        form.append("file", file);
        if (!sessionId) {
          // Compatibility path: local mode and older servers still accept FormData through FastAPI.
          const projectId = chosenProject ?? (await request("/api/v1/projects").then((body) => body.projects ?? []).catch(() => []))
            .find((item) => DEFAULT_PROJECT_NAMES.includes(item.name))?.id;
          if (projectId) {
            try { result = await request(`/api/v1/projects/${projectId}/documents`, { method: "POST", body: form, timeoutMs: 180_000 }); } catch (failure) { if (chosenProject || ![404, 405, 503].includes(failure.status)) throw failure; }
          }
          if (!result) sessionId = await ensureUploadSession();
        }
        if (!result) result = await request(`/api/v1/sessions/${sessionId}/documents`, { method: "POST", body: form, timeoutMs: 180_000 });
      }
      sessionId = result.session_id ?? sessionId;
      const document = { ...result.document };
      if (folderId && capability?.enabled) document.folder_id = folderId;
      if (folderId && !capability?.enabled && chosenProject) {
        try {
          const placed = await request(`/api/v1/projects/${chosenProject}/documents/${document.id}`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ folder_id: folderId, expected_version: document.library_version ?? 1 }) });
          document.folder_id = placed.document.folder_id;
          document.library_version = placed.document.version;
        } catch (failure) {
          document.location_error = failure.message || "Tài liệu đã tải lên, nhưng chưa đưa vào được thư mục. Bạn có thể chọn lại thư mục trong menu tài liệu.";
        }
      }
      // A list request sent before this upload finished would come back without it: its reply is dropped.
      loadSeq.current += 1;
      invalidateQueries(["account", accountScope, "sessions"]);
      remember(document.id);
      // Shown from the pending list until the server's own list has it (not added to that list here,
      // or the first reply without it would count as "the server has it" and drop it).
      setPending((current) => ({ ...current, [document.id]: { sessionId, projectId: chosenProject, document, accountScope, at: Date.now() } }));
      select(document.id);
      load({ force: true }).catch(() => {});
      return document;
    } finally {
      uploadBusy.current = false;
      setUploading(null);
    }
  }, [uploadTarget.sessionId, uploadTarget.many, uploadTarget.title, load, select, enabled, startGuest, remember, accountScope]);

  // Rename and delete show at once; the server's list follows.
  const patchDocument = useCallback((report, change) => {
    setSessions((current) => current.map((session) => session.id !== report.sessionId ? session : {
      ...session,
      documents: (session.documents ?? []).flatMap((item) => (item.id !== report.id ? [item] : change ? [{ ...item, ...change }] : [])),
    }));
    setPending((current) => { if (!current[report.id]) return current; const next = { ...current }; if (change) next[report.id] = { ...next[report.id], document: { ...next[report.id].document, ...change } }; else delete next[report.id]; return next; });
  }, []);

  const rename = useCallback(async (report, name) => {
    const fileName = name.trim();
    if (!fileName) return;
    await request(`/api/v1/sessions/${report.sessionId}/documents/${report.id}`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ file_name: fileName }) });
    patchDocument(report, { file_name: fileName });
    invalidateQueries(["account", accountScope]);
    load({ force: true }).catch(() => {});
  }, [load, patchDocument, accountScope]);

  const moveToProject = useCallback(async (report, targetProject) => {
    if (!report.projectId) throw new Error("Không xác định được dự án hiện tại của tài liệu.");
    if (report.projectId === targetProject.id) return targetProject;
    const previousProjectId = report.projectId;
    // Reorder immediately; keep the override until the server catalog confirms it.
    setProjectOverrides((current) => ({ ...current, [report.id]: targetProject.id }));
    try {
      await request(`/api/v1/projects/${previousProjectId}/documents/${report.id}/project`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ project_id: targetProject.id }),
      });
      invalidateQueries(["account", accountScope, "sessions"]);
      load({ force: true }).then((freshSessions) => {
        const freshReport = flatten(freshSessions).find((item) => item.id === report.id);
        if (freshReport?.projectId === targetProject.id) {
          setProjectOverrides((current) => {
            if (current[report.id] !== targetProject.id) return current;
            const next = { ...current }; delete next[report.id]; return next;
          });
        }
      }).catch(() => {});
      return targetProject;
    } catch (error) {
      setProjectOverrides((current) => current[report.id] === targetProject.id
        ? { ...current, [report.id]: previousProjectId }
        : current);
      throw error;
    }
  }, [accountScope, load]);

  const remove = useCallback(async (report) => {
    await request(`/api/v1/sessions/${report.sessionId}/documents/${report.id}`, { method: "DELETE" });
    discardClientDocument(report);
    if (report.id === selectedId) { lastSelected.current = null; select(null); }
    patchDocument(report, null);
    invalidateQueries(["account", accountScope]);
    load({ force: true }).catch(() => {});
  }, [load, select, selectedId, patchDocument, accountScope]);

  const discardProject = useCallback((projectId) => {
    reports.filter((report) => report.projectId === projectId).forEach(discardClientDocument);
    setSessions((current) => current.filter((session) => session.project_id !== projectId));
    setPending((current) => Object.fromEntries(Object.entries(current).filter(([, item]) => (item.projectId ?? item.document?.project_id) !== projectId)));
    if (reports.some((report) => report.id === selectedId && report.projectId === projectId)) { lastSelected.current = null; select(null); }
  }, [reports, selectedId, select]);

  const reextract = useCallback(async (report) => {
    const result = await request(`/api/v1/sessions/${report.sessionId}/documents/${report.id}/extraction`, { method: "POST" });
    remember(report.id);
    invalidateQueries(["account", accountScope]);
    await load({ force: true });
    return result;
  }, [load, remember, accountScope]);

  return { reports, selected, select, loading: loading || Boolean(enabled && !loads && !error), error, retry, reload: load, patchDocument, upload, uploading, uploadTarget, rename, remove, discardProject, moveToProject, reextract, anyProcessing, lost, clearLost: () => setLost(null), isMine };
}
