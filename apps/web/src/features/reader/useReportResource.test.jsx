/** @vitest-environment jsdom */
import { act, cleanup, renderHook, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
const { requestMock } = vi.hoisted(() => ({ requestMock: vi.fn() }));
vi.mock("../../shared/api/client.js", () => ({ request: requestMock }));
import { clearQueryCache, queryClient } from "../../shared/api/queryCache.js";
import { pruneReadingCache, reportResourceKey, useReportResource, READING_STALE_MS } from "./useReportResource.js";
const doc = (id = "A", extra = {}) => ({ id, sessionId: "chat", version_id: "v1", source_format: "pdf", extraction_status: "ready", extraction_sha256: "hash1", ...extra });
const data = (value = "10") => ({ data_revision: 1, evidences: [{ evidence_key: "cell", current_numeric_value: value }] });
beforeEach(() => { clearQueryCache(); });
afterEach(() => { cleanup(); clearQueryCache(); requestMock.mockReset(); vi.restoreAllMocks(); });
it("reuses evidence resources immediately for A to B to A within the freshness window", async () => {
  requestMock.mockImplementation(async (path) => data(path.includes("/A/") ? "10" : "20"));
  const hook = renderHook(({ report }) => useReportResource("evidences", report, "alice"), { initialProps: { report: doc() } });
  await waitFor(() => expect(hook.result.current.data?.evidences[0].current_numeric_value).toBe("10"));
  hook.rerender({ report: doc("B") });
  expect(hook.result.current.data).toBeUndefined();
  await waitFor(() => expect(hook.result.current.data?.evidences[0].current_numeric_value).toBe("20"));
  hook.rerender({ report: doc() });
  expect(hook.result.current.data.evidences[0].current_numeric_value).toBe("10");
  await waitFor(() => expect(hook.result.current.loading).toBe(false));
  expect(requestMock).toHaveBeenCalledTimes(2);
});
it("does not reuse an account, version or extraction's numbers", async () => {
  requestMock.mockResolvedValue(data());
  const hook = renderHook(({ owner, report }) => useReportResource("evidences", report, owner), { initialProps: { owner: "alice", report: doc() } });
  await waitFor(() => expect(hook.result.current.loading).toBe(false));
  for (const props of [{ owner: "bob", report: doc() }, { owner: "bob", report: doc("A", { version_id: "v2" }) }, { owner: "bob", report: doc("A", { version_id: "v2", extraction_sha256: "hash2" }) }]) {
    hook.rerender(props); expect(hook.result.current.data).toBeUndefined();
    await waitFor(() => expect(hook.result.current.loading).toBe(false));
  }
  expect(requestMock).toHaveBeenCalledTimes(4);
});
it("refetches expired data and supports explicit refresh while retaining opened numbers", async () => {
  let now = 10_000; vi.spyOn(Date, "now").mockImplementation(() => now); requestMock.mockResolvedValue(data());
  const first = renderHook(() => useReportResource("evidences", doc(), "alice"));
  await waitFor(() => expect(first.result.current.loading).toBe(false)); first.unmount(); now += READING_STALE_MS + 1;
  const hook = renderHook(() => useReportResource("evidences", doc(), "alice"));
  await waitFor(() => expect(requestMock).toHaveBeenCalledTimes(2));
  await waitFor(() => expect(hook.result.current.loading).toBe(false));
  requestMock.mockRejectedValue(new Error("Offline"));
  await act(async () => hook.result.current.load({ force: true }));
  expect(hook.result.current.data.evidences[0].current_numeric_value).toBe("10");
  expect(hook.result.current.error.message).toBe("Offline");
  expect(requestMock).toHaveBeenCalledTimes(3);
});
it("ignores an old evidence response after another document is selected", async () => {
  let finish; requestMock.mockImplementation(async (path) => path.includes("/A/") ? new Promise((resolve) => { finish = resolve; }) : data("20"));
  const hook = renderHook(({ report }) => useReportResource("evidences", report, "alice"), { initialProps: { report: doc() } });
  await waitFor(() => expect(finish).toBeTypeOf("function")); hook.rerender({ report: doc("B") });
  await waitFor(() => expect(hook.result.current.data?.evidences[0].current_numeric_value).toBe("20"));
  await act(async () => finish(data("10")));
  expect(hook.result.current.data.evidences[0].current_numeric_value).toBe("20");
});
it("does not turn a late overview read into an AI POST for a report the user has left", async () => {
  let finish, generation = false;
  requestMock.mockImplementation(async (path, options) => !options?.method && path.includes("/A/") && generation ? new Promise((resolve) => { finish = resolve; }) : { status: "missing" });
  const hook = renderHook(({ report }) => useReportResource("brief", report, "alice"), { initialProps: { report: doc() } });
  await waitFor(() => expect(hook.result.current.loading).toBe(false)); generation = true;
  let task; act(() => { task = hook.result.current.load({ force: true, generate: true }); });
  await waitFor(() => expect(finish).toBeTypeOf("function")); hook.rerender({ report: doc("B") });
  await act(async () => { finish({ status: "missing" }); await task; });
  expect(requestMock.mock.calls.filter(([, options]) => options?.method === "POST")).toHaveLength(0);
});
it("sends one overview generation even when invoked twice before a render", async () => {
  let finish; requestMock.mockImplementation(async (path, options) => options?.method === "POST" ? new Promise((resolve) => { finish = resolve; }) : { status: "missing" });
  const hook = renderHook(() => useReportResource("brief", doc(), "alice"));
  await waitFor(() => expect(hook.result.current.loading).toBe(false));
  let first, second; act(() => { first = hook.result.current.load({ force: true, generate: true }); second = hook.result.current.load({ force: true, generate: true }); });
  await waitFor(() => expect(finish).toBeTypeOf("function"));
  expect(requestMock.mock.calls.filter(([, options]) => options?.method === "POST")).toHaveLength(1);
  await act(async () => { finish({ status: "ready", brief: { structured_answer: { answer: "Ready" } } }); await Promise.all([first, second]); });
  expect(hook.result.current.data.status).toBe("ready");
});
it("clears evidence and rejects stale callbacks after identity invalidation", async () => {
  let finish; requestMock.mockResolvedValueOnce(data()).mockImplementation(() => new Promise((resolve) => { finish = resolve; }));
  const hook = renderHook(() => useReportResource("evidences", doc(), "alice"));
  await waitFor(() => expect(hook.result.current.loading).toBe(false));
  let pending; act(() => { pending = hook.result.current.load({ force: true }); });
  await waitFor(() => expect(finish).toBeTypeOf("function"));
  act(() => { clearQueryCache(); window.dispatchEvent(new CustomEvent("sourcelens:identity-changed", { detail: { reload: false } })); });
  await act(async () => { finish(data("99")); await pending; });
  expect(hook.result.current.data).toBeUndefined();
});
it("does not retain data after explicit access denial", async () => {
  requestMock.mockResolvedValue(data()); const hook = renderHook(() => useReportResource("evidences", doc(), "alice"));
  await waitFor(() => expect(hook.result.current.loading).toBe(false));
  requestMock.mockRejectedValue(Object.assign(new Error("Denied"), { status: 403 }));
  await act(async () => hook.result.current.load({ force: true }));
  expect(hook.result.current.data).toBeUndefined(); expect(hook.result.current.error.status).toBe(403);
});
it("invalidates this report on a correction event while ignoring a different account", async () => {
  requestMock.mockResolvedValue(data()); const hook = renderHook(() => useReportResource("evidences", doc(), "alice"));
  await waitFor(() => expect(hook.result.current.loading).toBe(false));
  act(() => window.dispatchEvent(new CustomEvent("sourcelens:reading-changed", { detail: { ownerId: "bob", sessionId: "chat", documentId: "A" } })));
  expect(requestMock).toHaveBeenCalledTimes(1); requestMock.mockResolvedValue(data("99"));
  act(() => window.dispatchEvent(new CustomEvent("sourcelens:reading-changed", { detail: { ownerId: "alice", sessionId: "chat", documentId: "A" } })));
  await waitFor(() => expect(hook.result.current.data?.evidences[0].current_numeric_value).toBe("99"));
});
it("does not read PDF evidence APIs for unsupported or unready formats", () => {
  renderHook(() => useReportResource("evidences", doc("N", { source_format: "docx" }), "alice"));
  renderHook(() => useReportResource("evidences", doc("P", { extraction_status: "processing" }), "alice"));
  expect(requestMock).not.toHaveBeenCalled();
});
it("bounds cache entry count and rejects an oversized payload", () => {
  for (let i = 0; i < 16; i += 1) queryClient.setQueryData(reportResourceKey("evidences", doc(String(i)), "alice"), data());
  expect(pruneReadingCache().count).toBe(12);
  const oversized = reportResourceKey("brief", doc("huge"), "alice"); queryClient.setQueryData(oversized, { text: "x".repeat(4 * 1024 * 1024 + 1) });
  expect(pruneReadingCache().bytes).toBeLessThanOrEqual(8 * 1024 * 1024);
  expect(queryClient.getQueryData(oversized)).toBeUndefined();
});

it("does not treat an invalid success payload as an empty reading", async () => {
  requestMock.mockResolvedValue({}); const hook = renderHook(() => useReportResource("evidences", doc(), "alice"));
  await waitFor(() => expect(hook.result.current.error?.code).toBe("INVALID_RESPONSE"));
  expect(hook.result.current.data).toBeUndefined();
});
it("drops resource cache on an identity event even without a prior shared cache clear", async () => {
  requestMock.mockResolvedValue(data()); const hook = renderHook(() => useReportResource("evidences", doc(), "alice"));
  await waitFor(() => expect(hook.result.current.loading).toBe(false));
  act(() => window.dispatchEvent(new CustomEvent("sourcelens:identity-changed", { detail: { reload: false } })));
  expect(hook.result.current.data).toBeUndefined();
  expect(queryClient.getQueryData(reportResourceKey("evidences", doc(), "alice"))).toBeUndefined();
});
it("invalidates an old write acknowledgement without changing the active report", async () => {
  requestMock.mockImplementation(async (path) => data(path.includes("/A/") ? "10" : "20"));
  const hook = renderHook(({ report }) => useReportResource("evidences", report, "alice"), { initialProps: { report: doc() } });
  await waitFor(() => expect(hook.result.current.loading).toBe(false)); const oldUpdate = hook.result.current.update, oldLoad = hook.result.current.load;
  hook.rerender({ report: doc("B") }); await waitFor(() => expect(hook.result.current.loading).toBe(false));
  let applied; act(() => { applied = oldUpdate(() => data("99")); });
  expect(applied).toBe(false); expect(hook.result.current.data.evidences[0].current_numeric_value).toBe("20");
  expect(queryClient.getQueryData(reportResourceKey("evidences", doc(), "alice"))).toBeUndefined();
  const count = requestMock.mock.calls.length; await act(async () => oldLoad({ force: true })); expect(requestMock).toHaveBeenCalledTimes(count);
});
it("rechecks a restored resource when the user explicitly retries after deletion", async () => {
  requestMock.mockResolvedValue(data()); const hook = renderHook(() => useReportResource("evidences", doc(), "alice"));
  await waitFor(() => expect(hook.result.current.loading).toBe(false));
  act(() => window.dispatchEvent(new CustomEvent("sourcelens:document-deleted", { detail: { sessionId: "chat", documentId: "A" } })));
  expect(hook.result.current.data).toBeUndefined();
  requestMock.mockResolvedValue(data("99")); await act(async () => hook.result.current.load({ force: true }));
  expect(hook.result.current.data.evidences[0].current_numeric_value).toBe("99");
});

it("rechecks after an in-flight overview becomes stale without leaving a permanent loading state", async () => {
  let finish, ready = false;
  const body = () => ready ? { status: "ready", brief: { structured_answer: { answer: "Current overview" } } } : { status: "missing" };
  requestMock.mockImplementation(async (path, options) => options?.method === "POST" ? new Promise((resolve) => { finish = resolve; }) : body());
  const hook = renderHook(() => useReportResource("brief", doc(), "alice"));
  await waitFor(() => expect(hook.result.current.loading).toBe(false));
  let task; act(() => { task = hook.result.current.load({ force: true, generate: true }); });
  await waitFor(() => expect(finish).toBeTypeOf("function"));
  act(() => window.dispatchEvent(new CustomEvent("sourcelens:reading-changed", { detail: { ownerId: "alice", sessionId: "chat", documentId: "A" } })));
  ready = true; await act(async () => { finish(body()); await task; });
  await waitFor(() => expect(hook.result.current.loading).toBe(false));
  expect(hook.result.current.data.status).toBe("ready");
  expect(requestMock.mock.calls.filter(([, options]) => options?.method === "POST")).toHaveLength(1);
});
