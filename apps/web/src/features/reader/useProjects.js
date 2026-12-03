import { useCallback, useEffect, useState } from "react";
import { request } from "../../shared/api/client.js";
import { invalidateQueries, queryCache } from "../../shared/api/queryCache.js";

const JSON_HEADERS = { "Content-Type": "application/json" };
// The names the server gives an account's default project (config.DEFAULT_PROJECT_NAMES).
const DEFAULT_NAMES = ["Báo cáo của tôi", "Workspace cá nhân"];

export const isDefaultProject = (project) => DEFAULT_NAMES.includes(project?.name);

/**
 * The account's projects for the sidebar. `available` is false where the server keeps no
 * projects (local JSON mode answers 503): the sidebar then shows one plain list.
 */
export function useProjects({ user = null, enabled = true } = {}) {
  const scope = user?.id ?? "public";
  const [projects, setProjects] = useState([]);
  const [available, setAvailable] = useState(false);

  const load = useCallback(async ({ force = false } = {}) => {
    if (!enabled || !user) { setProjects([]); setAvailable(false); return []; }
    try {
      const list = await queryCache(["account", scope, "projects"], async (signal) => (await request("/api/v1/projects", { signal })).projects ?? [], { staleTime: 5000, gcTime: 600000, force });
      setProjects(list); setAvailable(true);
      return list;
    } catch {
      setAvailable(false);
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

  return { projects, available, reload: refresh, create, rename, remove };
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
