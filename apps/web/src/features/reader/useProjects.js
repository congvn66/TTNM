import { useCallback, useEffect, useRef, useState } from "react";
import { request } from "../../shared/api/client.js";
import { invalidateQueries, queryCache } from "../../shared/api/queryCache.js";

import { notifyLibraryChange, onLibraryChange } from "../../shared/api/libraryEvents.js";

const JSON_HEADERS = { "Content-Type": "application/json" };
const DEFAULT_NAMES = ["Báo cáo của tôi", "Workspace cá nhân"];
export const isDefaultProject = (project) => DEFAULT_NAMES.includes(project?.name);

/** Owner-scoped projects and lazy folder trees. A failed refresh keeps the last good list. */
export function useProjects({ user = null, enabled = true } = {}) {
  const scope = user?.id ?? "public";
  const identity = useRef(scope);
  identity.current = scope;
  const [projects, setProjects] = useState([]);
  const [foldersByProject, setFoldersByProject] = useState({});
  const [folderStatus, setFolderStatus] = useState({});
  const [available, setAvailable] = useState(false);
  const [error, setError] = useState("");
  const [loadedScope, setLoadedScope] = useState(scope);
  const latest = useRef(0);
  const inFlight = useRef(new Map());

  const load = useCallback(async ({ force = false } = {}) => {
    const ticket = ++latest.current;
    if (!enabled || !user) { setProjects([]); setFoldersByProject({}); setFolderStatus({}); setAvailable(false); setLoadedScope(scope); return []; }
    try {
      const list = await queryCache(["account", scope, "projects"], async (signal) => (await request("/api/v1/projects", { signal })).projects ?? [], { staleTime: 5000, gcTime: 600000, force });
      if (ticket === latest.current && identity.current === scope) { setProjects(list); setAvailable(true); setError(""); setLoadedScope(scope); }
      return list;
    } catch (failure) {
      if (failure?.name === "AbortError") return [];
      if (ticket === latest.current && identity.current === scope) {
        if ([404, 405].includes(failure?.status) || failure?.code === "LIBRARY_REQUIRES_POSTGRES") { setProjects([]); setAvailable(false); }
        else setError(failure.message || "Chưa tải được danh sách dự án.");
      }
      return [];
    }
  }, [enabled, Boolean(user), scope]);

  useEffect(() => { setFoldersByProject({}); setFolderStatus({}); setError(""); load(); return () => { latest.current += 1; }; }, [load]);
  const refresh = useCallback(() => { invalidateQueries(["account", scope, "projects"]); return load({ force: true }); }, [load, scope]);
  useEffect(() => onLibraryChange(scope, () => refresh().catch(() => {})), [scope, refresh]);
  const create = useCallback(async (name) => {
    const body = await request("/api/v1/projects", { method: "POST", headers: JSON_HEADERS, body: JSON.stringify({ name: name.trim() }) });
    if (identity.current === scope) { setProjects((current) => [body.project, ...current]); refresh().catch(() => {}); }
    return body.project;
  }, [refresh, scope]);
  const rename = useCallback(async (project, name) => {
    await request(`/api/v1/projects/${project.id}`, { method: "PATCH", headers: JSON_HEADERS, body: JSON.stringify({ name: name.trim() }) });
    if (identity.current === scope) { setProjects((current) => current.map((item) => item.id === project.id ? { ...item, name: name.trim() } : item)); refresh().catch(() => {}); }
  }, [refresh, scope]);
  const remove = useCallback(async (project) => {
    const result = await request(`/api/v1/projects/${project.id}?include_documents=true`, { method: "DELETE" });
    if (identity.current === scope) { setProjects((current) => current.filter((item) => item.id !== project.id)); notifyLibraryChange(scope); }
    return result;
  }, [refresh, scope]);

  const loadFolders = useCallback((project, { force = false } = {}) => {
    const key = `${scope}:${project.id}`;
    if (!force && inFlight.current.has(key)) return inFlight.current.get(key);
    if (identity.current === scope) setFolderStatus((current) => ({ ...current, [project.id]: { loading: true, error: "" } }));
    const task = queryCache(["account", scope, "folders", project.id], async (signal) => {
      const body = await request(`/api/v1/projects/${project.id}/folders`, { signal });
      return (body.folders ?? []).map((folder) => ({ ...folder, project_id: project.id }));
    }, { staleTime: 30_000, gcTime: 600_000, force }).then((folders) => {
      if (identity.current === scope && inFlight.current.get(key) === task) { setFoldersByProject((current) => ({ ...current, [project.id]: folders })); setFolderStatus((current) => ({ ...current, [project.id]: { loading: false, error: "" } })); }
      return folders;
    }).catch((failure) => {
      if (identity.current === scope && inFlight.current.get(key) === task) setFolderStatus((current) => ({ ...current, [project.id]: { loading: false, error: failure?.name === "AbortError" ? "" : failure.message || "Chưa tải được thư mục." } }));
      throw failure;
    }).finally(() => { if (inFlight.current.get(key) === task) inFlight.current.delete(key); });
    inFlight.current.set(key, task);
    return task;
  }, [scope]);

  const saveFolder = useCallback(async (project, { id = null, name, parent_id = null, version = 1 }) => {
    const body = await request(id ? `/api/v1/folders/${id}` : `/api/v1/projects/${project.id}/folders`, {
      method: id ? "PATCH" : "POST", headers: JSON_HEADERS,
      body: JSON.stringify({ name: name.trim(), parent_id, ...(id ? { expected_version: version } : {}) }),
    });
    if (identity.current === scope) {
      const folder = { ...body.folder, project_id: project.id };
      setFoldersByProject((current) => ({ ...current, [project.id]: [...(current[project.id] ?? []).filter((item) => item.id !== folder.id), folder] }));
      invalidateQueries(["account", scope, "folders", project.id]);
    }
    return body.folder;
  }, [scope]);
  const removeFolder = useCallback(async (folder) => {
    const body = await request(`/api/v1/folders/${folder.id}`, { method: "DELETE" });
    if (identity.current === scope) {
      const ids = new Set(body.archived_folder_ids ?? [folder.id]);
      setFoldersByProject((current) => ({ ...current, [folder.project_id]: (current[folder.project_id] ?? []).filter((item) => !ids.has(item.id)) }));
      invalidateQueries(["account", scope, "folders", folder.project_id]);
      invalidateQueries(["account", scope, "sessions"]);
    }
    return body;
  }, [scope]);
  const placeDocument = useCallback(async (report, folderId) => {
    const body = await request(`/api/v1/projects/${report.projectId}/documents/${report.id}`, {
      method: "PATCH", headers: JSON_HEADERS,
      body: JSON.stringify({ folder_id: folderId || null, expected_version: report.library_version ?? 1 }),
    });
    if (identity.current === scope) invalidateQueries(["account", scope, "sessions"]);
    return body.document;
  }, [scope]);
  const moveFolder = useCallback(async (folder, targetProject) => {
    const source = projects.find((item) => item.id === folder.project_id);
    if (!source || source.id === targetProject.id) return;
    await request(`/api/v1/folders/${folder.id}/project`, { method: "PATCH", headers: JSON_HEADERS, body: JSON.stringify({ project_id: targetProject.id, expected_version: folder.version ?? 1 }) });
    await Promise.allSettled([loadFolders(source, { force: true }), loadFolders(targetProject, { force: true })]);
    refresh().catch(() => {});
    return targetProject;
  }, [loadFolders, projects, refresh]);

  return { projects: loadedScope === scope ? projects : [], available: loadedScope === scope && available, error,
    foldersByProject: loadedScope === scope ? foldersByProject : {}, folderStatus: loadedScope === scope ? folderStatus : {},
    loadFolders, saveFolder, removeFolder, placeDocument, moveFolder, reload: refresh, create, rename, remove };
}

/**
 * Reports under their projects, for the sidebar: the default project first, then the others
 * in the server's order (most recently changed first). A project with no report still shows,
 * so a new one can take uploads. Reports whose project is unknown go under the default one.
 */
export function groupReports(reports, projects) {
  const ordered = [...projects.filter(isDefaultProject), ...projects.filter((project) => !isDefaultProject(project))];
  const known = new Set(ordered.map((project) => project.id));
  const home = ordered.find(isDefaultProject)?.id ?? ordered[0]?.id ?? null;
  const byProject = new Map(ordered.map((project) => [project.id, []]));
  for (const report of reports) {
    const key = known.has(report.projectId) ? report.projectId : home;
    if (key) byProject.get(key).push(report);
  }
  return ordered.map((project) => ({ project, reports: byProject.get(project.id) }));
}
