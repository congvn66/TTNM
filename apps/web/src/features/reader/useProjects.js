import { useCallback, useEffect, useRef, useState } from "react";
import { request } from "../../shared/api/client.js";
import { invalidateQueries, queryCache } from "../../shared/api/queryCache.js";

const JSON_HEADERS = { "Content-Type": "application/json" };
// The names the server gives an account's default project (config.DEFAULT_PROJECT_NAMES).
const DEFAULT_NAMES = ["Báo cáo của tôi", "Workspace cá nhân"];

export const isDefaultProject = (project) => DEFAULT_NAMES.includes(project?.name);

// The server keeps no projects here (local JSON mode answers 503; older servers 404/405).
const NO_PROJECTS = [404, 405, 503];

/**
 * The account's projects for the sidebar. `available` is false where the server keeps no
 * projects: the sidebar then shows one plain list. Any other failure (a network blip, a 500)
 * keeps the last list, so the groups do not vanish until the next load.
 */
export function useProjects({ user = null, enabled = true } = {}) {
  const scope = user?.id ?? "public";
  const [projects, setProjects] = useState([]);
  const [foldersByProject, setFoldersByProject] = useState({});
  const [available, setAvailable] = useState(false);
  // Only the latest load may change the list: a late reply (e.g. for an account just signed out
  // of) must not show that account's projects.
  const latest = useRef(0);

  const load = useCallback(async ({ force = false } = {}) => {
    const ticket = ++latest.current;
    if (!enabled || !user) { setProjects([]); setFoldersByProject({}); setAvailable(false); return []; }
    try {
      const list = await queryCache(["account", scope, "projects"], async (signal) => (await request("/api/v1/projects", { signal })).projects ?? [], { staleTime: 5000, gcTime: 600000, force });
      if (ticket === latest.current) { setProjects(list); setAvailable(true); }
      return list;
    } catch (error) {
      if (ticket === latest.current && NO_PROJECTS.includes(error?.status)) { setProjects([]); setAvailable(false); }
      return [];
    }
  }, [enabled, user, scope]);

  useEffect(() => { load(); }, [load]);

  const refresh = useCallback(() => { invalidateQueries(["account", scope]); return load({ force: true }); }, [load, scope]);

  const create = useCallback(async (name) => {
    const body = await request("/api/v1/projects", { method: "POST", headers: JSON_HEADERS, body: JSON.stringify({ name: name.trim() }) });
    setProjects((current) => [body.project, ...current]);
    refresh().catch(() => {});
    return body.project;
  }, [refresh]);

  const rename = useCallback(async (project, name) => {
    await request(`/api/v1/projects/${project.id}`, { method: "PATCH", headers: JSON_HEADERS, body: JSON.stringify({ name: name.trim() }) });
    setProjects((current) => current.map((item) => (item.id === project.id ? { ...item, name: name.trim() } : item)));
    refresh().catch(() => {});
  }, [refresh]);

  const remove = useCallback(async (project) => {
    await request(`/api/v1/projects/${project.id}`, { method: "DELETE" });
    setProjects((current) => current.filter((item) => item.id !== project.id));
    refresh().catch(() => {});
  }, [refresh]);

  const loadFolders = useCallback(async (project, { force = false } = {}) => {
    const result = await queryCache(["account", scope, "library", project.id], async (signal) => request(`/api/v1/projects/${project.id}/library`, { signal }), { staleTime: 30000, gcTime: 600000, force });
    setFoldersByProject((current) => ({ ...current, [project.id]: result.folders ?? [] }));
    return result.folders ?? [];
  }, [scope]);

  const moveFolder = useCallback(async (folder, targetProject) => {
    const sourceProject = folder.project_id ?? folder.projectId;
    if (!sourceProject || sourceProject === targetProject.id) return;
    await request(`/api/v1/folders/${folder.id}/project`, {
      method: "PATCH", headers: JSON_HEADERS,
      body: JSON.stringify({ project_id: targetProject.id, expected_version: folder.version ?? 1 }),
    });
    invalidateQueries(["account", scope, "library", sourceProject]);
    invalidateQueries(["account", scope, "library", targetProject.id]);
    const source = projects.find((item) => item.id === sourceProject);
    await Promise.allSettled([
      ...(source ? [loadFolders(source, { force: true })] : []),
      loadFolders(targetProject, { force: true }),
    ]);
    refresh().catch(() => {});
    return targetProject;
  }, [loadFolders, projects, refresh, scope]);

  return { projects, available, foldersByProject, loadFolders, moveFolder, reload: refresh, create, rename, remove };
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
