/** @vitest-environment jsdom */
import { act, cleanup, renderHook, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
const { requestMock } = vi.hoisted(() => ({ requestMock: vi.fn() }));
vi.mock("../../shared/api/client.js", () => ({ request: requestMock }));
import { useProjects } from "./useProjects.js";
import { clearQueryCache } from "../../shared/api/queryCache.js";
const project = { id: "p", name: "Reports" };
afterEach(() => { cleanup(); clearQueryCache(); requestMock.mockReset(); });
it("honors a forced folder refresh while the old folder request is still running", async () => {
  const waiting = [];
  requestMock.mockImplementation(async (path) => path.endsWith("/folders") ? new Promise((resolve) => waiting.push(resolve)) : { projects: [project] });
  const { result } = renderHook(() => useProjects({ user: { id: "alice" } }));
  await waitFor(() => expect(result.current.available).toBe(true));
  let old;
  act(() => { old = result.current.loadFolders(project).catch((error) => error); });
  await waitFor(() => expect(waiting).toHaveLength(1));
  let fresh;
  act(() => { fresh = result.current.loadFolders(project, { force: true }).catch((error) => error); });
  await waitFor(() => expect(waiting).toHaveLength(2));
  await act(async () => waiting[0]({ folders: [{ id: "old", name: "Deleted folder" }] }));
  expect(result.current.folderStatus.p.loading).toBe(true);
  await act(async () => { waiting[1]({ folders: [{ id: "new", name: "Current folder" }] }); await fresh; });
  expect(result.current.foldersByProject.p.map((folder) => folder.id)).toEqual(["new"]);
  expect(await old).toMatchObject({ name: "AbortError" });
});
it("does not publish an old owner's folder response into another account", async () => {
  let finish;
  requestMock.mockImplementation(async (path) => path.endsWith("/folders") ? new Promise((resolve) => { finish = resolve; }) : { projects: [project] });
  const { result, rerender } = renderHook(({ id }) => useProjects({ user: { id } }), { initialProps: { id: "alice" } });
  await waitFor(() => expect(result.current.available).toBe(true));
  let pending;
  act(() => { pending = result.current.loadFolders(project).catch((error) => error); });
  await waitFor(() => expect(finish).toBeTypeOf("function"));
  rerender({ id: "bob" });
  await act(async () => { finish({ folders: [{ id: "private", name: "Alice only" }] }); await pending; });
  expect(result.current.foldersByProject.p).toBeUndefined();
});
