/** @vitest-environment jsdom */
import { act, renderHook, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

vi.mock("../../shared/api/client.js", () => ({ request: vi.fn() }));
vi.mock("../../shared/api/uploads.js", () => ({ directUploadCapability: vi.fn().mockResolvedValue({ enabled: false }), directUploadPdf: vi.fn() }));
import { request } from "../../shared/api/client.js";
import { useReports } from "./useReports.js";
import { clearQueryCache } from "../../shared/api/queryCache.js";

const SESSIONS = { sessions: [{ id: "s1", title: "Báo cáo của tôi", documents: [{ id: "d1", file_name: "a.pdf", extraction_status: "ready", created_at: "2026-11-28" }] }] };

afterEach(() => { clearQueryCache(); localStorage.clear(); window.history.replaceState({}, "", "/"); vi.clearAllMocks(); });

describe("useReports remembered report", () => {
  it("drops a remembered report this account does not have, without a message", async () => {
    localStorage.setItem("sourcelens-report-v2", "other-account-doc");
    request.mockResolvedValue(SESSIONS);
    const { result } = renderHook(() => useReports({ user: { id: "u1" } }));
    await waitFor(() => expect(result.current.loading).toBe(false));
    await waitFor(() => expect(localStorage.getItem("sourcelens-report-v2")).toBeNull(), { timeout: 4000 });
    expect(result.current.lost).toBeNull();
    expect(result.current.selected).toBeNull();
  });

  it("says so when the address asks for a report that is not there", async () => {
    window.history.replaceState({}, "", "/?r=gone-doc");
    request.mockResolvedValue(SESSIONS);
    const { result } = renderHook(() => useReports({ user: { id: "u1" } }));
    await waitFor(() => expect(result.current.lost).toBe(""), { timeout: 4000 });
  });
});


describe("useReports upload into a project", () => {
  it("sends the file to the project the sidebar chose, not the open report's chat", async () => {
    request.mockImplementation(async (path, options = {}) => {
      if (path === "/api/v1/sessions") return SESSIONS;
      if (path === "/api/v1/projects/p9/documents" && options.method === "POST") return { session_id: "s9", document: { id: "d9", file_name: "b.pdf", extraction_status: "queued" } };
      throw new Error(`unexpected ${path}`);
    });
    const { result } = renderHook(() => useReports({ user: { id: "u1" } }));
    await waitFor(() => expect(result.current.loading).toBe(false));
    await act(async () => { await result.current.upload(new File(["%PDF"], "b.pdf", { type: "application/pdf" }), { projectId: "p9" }); });
    expect(request.mock.calls.some(([path, options]) => path === "/api/v1/projects/p9/documents" && options?.method === "POST")).toBe(true);
    expect(result.current.reports.find((report) => report.id === "d9")?.projectId).toBe("p9");
  });

  it("keeps GET sessions read-only and creates the default session only when upload needs it", async () => {
    let sessions = [];
    request.mockImplementation(async (path, options = {}) => {
      if (path === "/api/v1/sessions" && options.method === "POST") {
        const session = { id: "created-on-upload", title: "Báo cáo của tôi", documents: [] };
        sessions = [session];
        return { session };
      }
      if (path === "/api/v1/sessions") return { sessions };
      if (path === "/api/v1/projects") return { projects: [] };
      if (path === "/api/v1/sessions/created-on-upload/documents") {
        const document = { id: "uploaded", file_name: "new.pdf", extraction_status: "queued" };
        sessions = [{ ...sessions[0], documents: [document] }];
        return { session_id: "created-on-upload", document };
      }
      throw new Error(`unexpected ${path}`);
    });
    const { result } = renderHook(() => useReports({ user: { id: "u-empty" } }));
    await waitFor(() => expect(result.current.loading).toBe(false));
    expect(request.mock.calls.filter(([path, options]) => path === "/api/v1/sessions" && options?.method === "POST")).toHaveLength(0);

    await act(async () => { await result.current.upload(new File(["%PDF"], "new.pdf", { type: "application/pdf" })); });

    expect(request.mock.calls.filter(([path, options]) => path === "/api/v1/sessions" && options?.method === "POST")).toHaveLength(1);
    expect(request.mock.calls.some(([path]) => path === "/api/v1/sessions/created-on-upload/documents")).toBe(true);
  });
});

it("clears client document state for every archived project's document, leaving other projects alone", async () => {
  request.mockResolvedValue({ sessions: [
    { id: "s1", project_id: "p1", documents: [{ id: "d1", file_name: "A.pdf" }, { id: "d2", file_name: "B.pdf" }] },
    { id: "s2", project_id: "p2", documents: [{ id: "d3", file_name: "C.pdf" }] },
  ] });
  const removed = []; const receive = (event) => removed.push(event.detail.documentId);
  window.addEventListener("sourcelens:document-deleted", receive);
  try {
    const hook = renderHook(() => useReports({ user: { id: "u" } }));
    await waitFor(() => expect(hook.result.current.reports).toHaveLength(3));
    act(() => hook.result.current.discardProject("p1"));
    expect(removed).toEqual(["d1", "d2"]);
    expect(hook.result.current.reports.map((report) => report.id)).toEqual(["d3"]);
  } finally { window.removeEventListener("sourcelens:document-deleted", receive); }
});
