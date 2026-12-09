/** @vitest-environment jsdom */
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { act, renderHook, waitFor } from "@testing-library/react";
const { requestMock } = vi.hoisted(() => ({ requestMock: vi.fn() }));
vi.mock("../../shared/api/client.js", () => ({ API: "http://localhost:8000", request: requestMock }));
import { clearQueryCache, queryClient } from "../../shared/api/queryCache.js";
import { useConversation } from "./useConversation.js";
import { friendlyError } from "./Notes.jsx";

const report = { id: "doc", sessionId: "s" };
const user = (id, body) => ({ id, role: "user", document_id: "doc", body });
const working = (id) => ({ id, role: "assistant", document_id: "doc", status: "processing", body: "" });

/** A fake server: `messages` is what GET returns; `post` answers a question. */
function server({ messages = [], post, getDelay = null } = {}) {
  const state = { messages, posts: [], cancels: [], gets: 0 };
  requestMock.mockImplementation(async (path, options = {}) => {
    if (path.startsWith("/api/v1/sessions/s/messages?")) {
      state.gets += 1;
      if (getDelay) await getDelay();
      if (state.down) throw new Error("Không kết nối được. Thử lại.");
      return { messages: state.messages.map((message, index) => ({ ...message, sequence_no: message.sequence_no ?? index + 1 })), has_more: false, next_before_sequence: null,
        latest_sequence: state.messages.length, direction: new URL(path, "http://localhost").searchParams.has("after_sequence") ? "newer" : "recent", conversation_revision: JSON.stringify(state.messages) };
    }
    if (path === "/api/v1/sessions/s/messages") { state.posts.push(options.headers["Idempotency-Key"]); return post(state, JSON.parse(options.body)); }
    if (path === "/api/v1/jobs") return { jobs: state.jobs ?? [] };
    if (path.endsWith("/cancel")) { state.cancels.push(path); return { status: "cancelled" }; }
    return {};
  });
  return state;
}

beforeEach(() => { localStorage.clear(); sessionStorage.clear(); });
afterEach(() => { clearQueryCache(); requestMock.mockReset(); vi.restoreAllMocks(); });

it("shows a cached conversation immediately while a stale copy refreshes in the background", async () => {
  let finish;
  queryClient.setQueryData(["account", "person", "conversation", "s", "doc"], [user("q", "Doanh thu?")], { updatedAt: Date.now() - 20_000 });
  server({ messages: [user("q", "Doanh thu?"), { id: "a", role: "assistant", document_id: "doc", body: "120" }], getDelay: () => new Promise((resolve) => { finish = resolve; }) });
  const { result } = renderHook(() => useConversation(report, "person"));
  expect(result.current.notes[0].question.body).toBe("Doanh thu?");
  expect(result.current.loading).toBe(false);
  await act(async () => { finish(); });
  await waitFor(() => expect(result.current.notes[0].reply?.body).toBe("120"));
});

it("sends a question asked before the conversation loaded once, not twice (G2-4)", async () => {
  let loadNow;
  const loaded = new Promise((resolve) => { loadNow = resolve; });
  const state = server({ getDelay: () => loaded, post: async (state, body) => {
    state.messages = [user("q", body.question), { id: "a", role: "assistant", document_id: "doc", status: "completed", body: "30" }];
    return { user_message: state.messages[0], assistant_message: state.messages[1] };
  } });
  const { result } = renderHook(() => useConversation(report));
  await act(async () => { result.current.ask("Tổng là bao nhiêu?"); });
  await act(async () => { loadNow(); });
  await waitFor(() => expect(result.current.notes).toHaveLength(1));
  expect(state.posts).toHaveLength(1);
  expect(result.current.pending).toHaveLength(0);
});

it("stops a question still being sent, then stops the job the server queued for it (F2-3)", async () => {
  let accept;
  const state = server({ post: (state, body) => new Promise((resolve) => { accept = () => {
    state.messages = [user("q", body.question), working("a")];
    resolve({ user_message: state.messages[0], assistant_message: state.messages[1], job: { id: "job-1" } });
  }; }) });
  const { result } = renderHook(() => useConversation(report));
  await waitFor(() => expect(result.current.loadedId).toBe("doc"));
  act(() => { result.current.ask("Hỏi chậm"); });
  await waitFor(() => expect(result.current.pending[0]?.status).toBe("asking"));
  expect(typeof result.current.pending[0].stop).toBe("function");
  await act(async () => { await result.current.pending[0].stop(); });
  expect(result.current.pending[0].status).toBe("stopped");
  expect(result.current.asking).toBe(false);
  await act(async () => { accept(); });
  await waitFor(() => expect(state.cancels).toEqual(["/api/v1/jobs/job-1/cancel"]));
  // The server's own card (now stopped) takes the place of the pending one.
  await waitFor(() => expect(result.current.pending).toHaveLength(0));
});

it("drops a failed question the server saved anyway, so it is not asked twice", async () => {
  server({ post: async (state, body) => {
    // A 500 without CORS headers: the server saved the question, the browser sees a network error.
    state.messages = [user("q", body.question), working("a")];
    throw new Error("Không kết nối được. Thử lại.");
  } });
  const { result } = renderHook(() => useConversation(report));
  await waitFor(() => expect(result.current.loadedId).toBe("doc"));
  await act(async () => { await result.current.ask("Doanh thu?"); });
  expect(result.current.pending).toHaveLength(0);
  expect(result.current.notes).toHaveLength(1);
});

it("says the server failed, not the network, when the server answers other requests (F2-3)", async () => {
  server({ post: async () => { throw new Error("Không kết nối được. Thử lại."); } });
  const { result } = renderHook(() => useConversation(report));
  await waitFor(() => expect(result.current.loadedId).toBe("doc"));
  await act(async () => { await result.current.ask("Doanh thu?"); });
  expect(result.current.pending[0].status).toBe("failed");
  expect(friendlyError(result.current.pending[0].errorObject)).toBe("Máy chủ gặp lỗi. Thử lại.");
});

it("keeps a failed question after a reload, and retries it with the same key (D2-12)", async () => {
  const state = server({ post: async () => { throw Object.assign(new Error("Hệ thống đang quá tải."), { status: 502, code: "AI_PROVIDER_UNAVAILABLE", detail: { provider_http_status: 429 } }); } });
  const first = renderHook(() => useConversation(report, "account-a"));
  await waitFor(() => expect(first.result.current.loadedId).toBe("doc"));
  await act(async () => { await first.result.current.ask("Doanh thu?"); });
  const failed = first.result.current.pending[0];
  expect(friendlyError(failed.errorObject)).toBe("Hệ thống đang quá tải.");
  first.unmount();

  const otherAccount = renderHook(() => useConversation(report, "account-b"));
  await waitFor(() => expect(otherAccount.result.current.loadedId).toBe("doc"));
  expect(otherAccount.result.current.pending).toHaveLength(0);
  otherAccount.unmount();

  const second = renderHook(() => useConversation(report, "account-a"));
  await waitFor(() => expect(second.result.current.pending.map((item) => [item.question, item.status])).toEqual([["Doanh thu?", "failed"]]));
  await act(async () => { await second.result.current.ask("Doanh thu?", second.result.current.pending[0].id); });
  expect(state.posts).toEqual([failed.key, failed.key]);
  expect(second.result.current.pending).toHaveLength(1);
  // Dismissing it forgets it for good.
  act(() => second.result.current.dismiss(second.result.current.pending[0].id));
  second.unmount();
  const third = renderHook(() => useConversation(report));
  await waitFor(() => expect(third.result.current.loadedId).toBe("doc"));
  expect(third.result.current.pending).toHaveLength(0);
});

it("turns a question the server took but never listed into a failed card", async () => {
  server({ post: async (state, body) => ({ user_message: user("q", body.question), assistant_message: working("a"), job: { id: "j" } }) });
  const { result } = renderHook(() => useConversation(report));
  await waitFor(() => expect(result.current.loadedId).toBe("doc"));
  await act(async () => { await result.current.ask("Doanh thu?"); });
  expect(result.current.pending[0].status).toBe("sent");
  const now = Date.now();
  vi.spyOn(Date, "now").mockReturnValue(now + 31_000);
  await act(async () => { await result.current.reload(); });
  await waitFor(() => expect(result.current.pending[0].status).toBe("failed"));
  expect(friendlyError(result.current.pending[0].errorObject)).toBe("Câu hỏi chưa được lưu. Thử lại.");
});


it("keeps loaded messages when refresh fails and recovers without resetting the conversation", async () => {
  const state = server({ messages: [user("q", "Đã lưu")] });
  const hook = renderHook(() => useConversation(report, "person"));
  await waitFor(() => expect(hook.result.current.loadedId).toBe("doc"));
  state.down = true;
  await act(async () => { await hook.result.current.reload().catch(() => {}); });
  expect(hook.result.current.error).toBeTruthy();
  expect(hook.result.current.notes[0].question.body).toBe("Đã lưu");
  state.down = false;
  await act(async () => hook.result.current.reload());
  expect(hook.result.current.error).toBe("");
  expect(hook.result.current.notes).toHaveLength(1);
});

it("loads an older page without resetting the forward cursor or duplicating a pair", async () => {
  let olderFails = true;
  const question = (id, sequence) => ({ ...user(id, id), sequence_no: sequence });
  requestMock.mockImplementation(async (path) => {
    const params = new URL(path, "http://localhost").searchParams;
    if (params.has("before_sequence")) {
      if (olderFails) throw new Error("offline");
      return { messages: [question("q1", 1)], direction: "older", has_more: false, latest_sequence: 1, conversation_revision: "r" };
    }
    return { messages: [question("q2", 3)], direction: params.has("after_sequence") ? "newer" : "recent", has_more: !params.has("after_sequence"), next_before_sequence: 3, latest_sequence: 3, conversation_revision: "r" };
  });
  const hook = renderHook(() => useConversation(report, "person"));
  await waitFor(() => expect(hook.result.current.hasMore).toBe(true));
  await act(async () => hook.result.current.loadOlder());
  expect(hook.result.current.olderError).toBe("offline");
  expect(hook.result.current.notes.map((n) => n.id)).toEqual(["q2"]);
  olderFails = false;
  await act(async () => hook.result.current.loadOlder());
  expect(hook.result.current.olderError).toBe("");
  expect(hook.result.current.hasMore).toBe(false);
  expect(hook.result.current.notes.map((n) => n.id)).toEqual(["q1", "q2"]);
  await act(async () => hook.result.current.reload());
  expect(requestMock.mock.calls.some(([url]) => url.includes("after_sequence=3"))).toBe(true);
  expect(hook.result.current.notes.map((n) => n.id)).toEqual(["q1", "q2"]);
});

it("ignores a late history response after switching accounts", async () => {
  let release;
  const slow = new Promise((resolve) => { release = resolve; });
  requestMock.mockReturnValueOnce(slow).mockResolvedValue({ messages: [user("b", "B only")], latest_sequence: 1, has_more: false });
  const hook = renderHook(({ account }) => useConversation(report, account), { initialProps: { account: "a" } });
  hook.rerender({ account: "b" });
  expect(hook.result.current.notes).toEqual([]);
  await waitFor(() => expect(hook.result.current.notes[0]?.question.body).toBe("B only"));
  await act(async () => release({ messages: [user("a", "private A")], latest_sequence: 1, has_more: false }));
  expect(hook.result.current.notes.map((n) => n.question.body)).toEqual(["B only"]);
});

it("stops using the job id attached to its reply instead of fetching all jobs", async () => {
  const state = server({ messages: [user("q", "Dừng"), { ...working("a"), job_id: "owned-job", reply_to_message_id: "q" }] });
  const hook = renderHook(() => useConversation(report));
  await waitFor(() => expect(hook.result.current.notes[0]?.reply?.job_id).toBe("owned-job"));
  await act(async () => hook.result.current.stopReply(hook.result.current.notes[0].reply));
  expect(state.cancels).toEqual(["/api/v1/jobs/owned-job/cancel"]);
  expect(requestMock.mock.calls.some(([url]) => url === "/api/v1/jobs")).toBe(false);
});

it("keeps a cold conversation loading while a forced replacement read is still pending", async () => {
  const waiting = [];
  server({ getDelay: () => new Promise((resolve) => waiting.push(resolve)) });
  const { result } = renderHook(() => useConversation(report, "person"));
  await waitFor(() => expect(waiting).toHaveLength(1));
  let refresh;
  act(() => { refresh = result.current.reload().catch((error) => error); });
  await waitFor(() => expect(waiting).toHaveLength(2));
  expect(result.current.loading).toBe(true); expect(result.current.error).toBe("");
  await act(async () => { waiting[1](); await refresh; waiting[0](); });
  expect(result.current.loading).toBe(false); expect(result.current.error).toBe("");
});
