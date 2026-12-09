import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { request } from "../../shared/api/client.js";
import { queryCache, queryClient, invalidateQueries } from "../../shared/api/queryCache.js";
import { usePolling } from "./usePolling.js";
import { useScopedState } from "../../shared/hooks/useScopedState.js";
import { conversationPageUrl, historyState, mergeHistory, oldestTurnSequence } from "./conversationState.js";

// Questions still being sent, so a reload can send them again (same key: the server answers once).
const ASKING_KEY = "sourcelens-asking-v2";
// Questions the server never took, kept so they stay in the list with "Thử lại" after a reload.
const FAILED_KEY = "sourcelens-failed-v2";
const FAILED_KEEP_MS = 24 * 60 * 60 * 1000;
const RESUME_WITHIN_MS = 10 * 60 * 1000;
// A question the server accepted should show up in the conversation; after this long without it, it was lost.
const LOST_AFTER_MS = 30_000;

function readList(storage, key) { try { return JSON.parse(storage().getItem(key) || "[]"); } catch { return []; } }
function writeList(storage, key, items) { try { if (items.length) storage().setItem(key, JSON.stringify(items)); else storage().removeItem(key); } catch { /* storage off */ } }
const session = () => sessionStorage;
const local = () => localStorage;
try {
  // Drop question text stored by the previous unscoped keys. It cannot be
  // safely assigned to an account after an identity switch.
  sessionStorage.removeItem("sourcelens-asking-v1");
  localStorage.removeItem("sourcelens-failed-v1");
} catch { /* storage may be disabled */ }
const scopedKey = (key, accountScope) => `${key}:${encodeURIComponent(accountScope || "anonymous")}`;
const readAsking = (accountScope) => readList(session, scopedKey(ASKING_KEY, accountScope));
const writeAsking = (items, accountScope) => writeList(session, scopedKey(ASKING_KEY, accountScope), items);

/** Failed questions of one report kept in this browser, newest last; old ones drop out. */
export function readFailed(reportId, accountScope = "anonymous") {
  return readList(local, scopedKey(FAILED_KEY, accountScope)).filter((item) => item.reportId === reportId && Date.now() - item.at < FAILED_KEEP_MS);
}
function keepFailed(item, accountScope) {
  const key = scopedKey(FAILED_KEY, accountScope);
  const others = readList(local, key).filter((entry) => entry.id !== item.id && Date.now() - entry.at < FAILED_KEEP_MS);
  writeList(local, key, [...others, item].slice(-40));
}
function forgetFailed(id, accountScope) {
  const key = scopedKey(FAILED_KEY, accountScope);
  writeList(local, key, readList(local, key).filter((entry) => entry.id !== id));
}

function isWorking(message) {
  return message?.role === "assistant" && (message.status === "processing" || message.structured_answer?.presentation === "processing_v1");
}

const errorFields = (error) => ({ message: error.message, code: error.code, status: error.status, detail: error.detail });

/**
 * Stop the background job writing one answer. The job id comes with the
 * accepted question; without it the job is found by its answer's id.
 * A job that already finished cannot be stopped, which is not an error.
 */
export async function cancelAnswer(assistantId, jobId = null) {
  let id = jobId;
  if (!id) {
    const jobs = (await request("/api/v1/jobs")).jobs ?? [];
    id = jobs.find((job) => job.kind === "answer_question" && job.payload?.assistant_message_id === assistantId && ["queued", "running"].includes(job.status))?.id ?? null;
  }
  if (!id) return false;
  try {
    await request(`/api/v1/jobs/${id}/cancel`, { method: "POST" });
    return true;
  } catch (error) {
    if (error.code === "JOB_NOT_CANCELLABLE") return false;
    throw error;
  }
}

/**
 * Pair each question with its reply, in time order. A reply that names its
 * question goes there; a reply that does not (the JSON backend sends no link)
 * belongs to the latest question before it.
 */
export function pairNotes(messages) {
  const byId = new Map(messages.filter((message) => message.role === "user").map((message) => [message.id, { id: message.id, question: message, reply: null }]));
  const notes = [];
  let lastQuestion = null;
  for (const message of messages) {
    if (message.role === "user") {
      lastQuestion = byId.get(message.id);
      notes.push(lastQuestion);
    } else if (message.role === "assistant") {
      const target = message.reply_to_message_id ? byId.get(message.reply_to_message_id) : lastQuestion;
      if (target && !target.reply) target.reply = message;
      else notes.push({ id: message.id, question: null, reply: message });
    }
  }
  return notes;
}

/**
 * Questions and answers about one report. Only the ask box waits while the AI answers.
 *
 * A question the client is still sending is a pending item:
 * "asking" (sending), "sent" (the server took it, not in the list yet),
 * "stopped" (the reader pressed Dừng) or "failed".
 */
export function useConversation(report, accountScope = "anonymous") {
  const scope = JSON.stringify([accountScope, report?.sessionId, report?.id]);
  const keyFor = (current) => ["account", accountScope, "conversation", current.sessionId, current.id];
  const cached = () => report ? queryClient.getQueryData(keyFor(report)) : undefined;
  const [history, setHistory] = useScopedState(scope, () => historyState(cached()));
  const messages = history.messages;
  const [pending, setPending] = useScopedState(scope, () => report ? readFailed(report.id, accountScope).map((item) => ({ ...item, status: "failed" })) : []);
  const [loading, setLoading] = useScopedState(scope, () => Boolean(report && !cached()));
  const [loadedId, setLoadedId] = useScopedState(scope, () => cached() ? report?.id : null);
  const [error, setError] = useScopedState(scope, "");
  const [loadingOlder, setLoadingOlder] = useScopedState(scope, false);
  const [olderError, setOlderError] = useScopedState(scope, "");
  const reportRef = useRef(report); reportRef.current = report;
  const accountScopeRef = useRef(accountScope); accountScopeRef.current = accountScope;
  const messagesRef = useRef(messages); messagesRef.current = messages;
  const historyRef = useRef(history); historyRef.current = history;
  const pendingRef = useRef(pending); pendingRef.current = pending;
  const olderBusy = useRef(null);
  const sentHere = useRef(new Set());
  const stopped = useRef(new Set());
  const stillHere = (current) => reportRef.current?.id === current.id && reportRef.current?.sessionId === current.sessionId && accountScopeRef.current === accountScope;

  /** New turns use a forward cursor; watched replies still receive their updates. */
  const load = useCallback(async ({ force = false, refresh = false, watchIds = [] } = {}) => {
    const current = reportRef.current;
    if (!current) return null;
    const key = keyFor(current);
    const before = historyState(queryClient.getQueryData(key) ?? historyRef.current);
    const watch = [...messagesRef.current.filter(isWorking).map((message) => message.id),
      ...pendingRef.current.map((item) => item.assistantId).filter(Boolean), ...watchIds];
    try {
      const result = await queryCache(key, async (signal) => {
        let combined = before;
        let after = before.loaded ? before.latest_sequence : null;
        let response;
        // Bound each poll; any remaining forward backlog resumes next poll.
        for (let count = 0; count < 3; count += 1) {
          response = await request(conversationPageUrl(current, { after, watch }), { signal });
          if (!stillHere(current)) return combined;
          const latest = queryClient.getQueryData(key);
          if (latest) combined = mergeHistory(combined, historyState(latest), "refresh");
          combined = mergeHistory(combined, response, after === null ? "recent" : "newer");
          if (!response.has_more || after === null) break;
          if (response.latest_sequence <= after) throw new Error("Không thể cập nhật cuộc trò chuyện. Hãy thử lại.");
          after = response.latest_sequence;
        }
        const changed = before.loaded && before.conversation_revision && response?.conversation_revision !== before.conversation_revision;
        if ((refresh || changed || before.needs_refresh) && combined.refresh_after_sequence === null) {
          const first = oldestTurnSequence(before.messages);
          if (first !== null) combined = { ...combined, refresh_after_sequence: first - 1,
            refresh_target_sequence: before.latest_sequence, refresh_revision: response?.conversation_revision ?? "", needs_refresh: false };
        }
        for (let count = 0; count < 3 && combined.refresh_after_sequence !== null; count += 1) {
          const cursor = combined.refresh_after_sequence;
          const page = await request(conversationPageUrl(current, { after: cursor, watch, limit: 100 }), { signal });
          if (!stillHere(current)) return combined;
          combined = mergeHistory(combined, page, "refresh");
          if (!page.has_more || page.latest_sequence >= combined.refresh_target_sequence) {
            combined = { ...combined, refresh_after_sequence: null, needs_refresh: Boolean(combined.refresh_revision && page.conversation_revision !== combined.refresh_revision) };
          } else {
            if (page.latest_sequence <= cursor) throw new Error("Không thể cập nhật lịch sử. Hãy thử lại.");
            combined = { ...combined, refresh_after_sequence: page.latest_sequence };
          }
        }
        return combined;
      }, { staleTime: 10_000, gcTime: 600_000, force });
      if (!stillHere(current)) return null;
      setHistory(result); setLoadedId(current.id); setError("");
      return result.messages;
    } catch (reason) {
      if (reason?.name !== "AbortError" && stillHere(current)) setError(reason.message || "Không tải được cuộc trò chuyện. Hãy thử lại.");
      throw reason;
    }
  }, [accountScope, scope]);

  const loadOlder = useCallback(async () => {
    const current = reportRef.current;
    if (!current || !historyRef.current.has_more || olderBusy.current === scope) return false;
    olderBusy.current = scope;
    setLoadingOlder(true); setOlderError("");
    const key = keyFor(current);
    try {
      const before = historyRef.current.next_before_sequence;
      const page = await request(conversationPageUrl(current, { before }));
      if (!stillHere(current)) return false;
      const merged = mergeHistory(queryClient.getQueryData(key) ?? historyRef.current, page, "older");
      queryClient.setQueryData(key, merged); setHistory(merged);
      return true;
    } catch (reason) {
      if (reason?.name !== "AbortError" && stillHere(current)) setOlderError(reason.message || "Không tải được tin nhắn trước. Hãy thử lại.");
      return false;
    } finally {
      if (olderBusy.current === scope) olderBusy.current = null;
      setLoadingOlder(false);
    }
  }, [accountScope, scope]);

  useEffect(() => {
    stopped.current.clear();
    if (!report) return undefined;
    let active = true;
    load().catch(() => {}).finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [report?.id, load]);

  // A pending item is done once its question or answer is in the list. One the server took but
  // never listed was lost (a failed save): it becomes a failed card, not a card that waits forever.
  useEffect(() => {
    const ids = new Set(messages.map((message) => message.id));
    setPending((items) => {
      let changed = false;
      const next = items.flatMap((item) => {
        if ((item.status === "sent" || item.status === "stopped") && (ids.has(item.assistantId) || ids.has(item.userId))) { changed = true; return []; }
        if (item.status === "sent" && loadedId && !error && !history.has_more_newer && history.refresh_after_sequence === null && Date.now() - item.sentAt > LOST_AFTER_MS) {
          changed = true;
          const failed = { ...item, status: "failed", errorObject: { message: "", code: "QUESTION_LOST" } };
          if (reportRef.current) keepFailed(storedFailed(failed, reportRef.current.id), accountScope);
          return [failed];
        }
        return [item];
      });
      return changed ? next : items;
    });
  }, [messages, loadedId, error, history.has_more_newer, history.refresh_after_sequence]);

  const working = messages.some(isWorking) || pending.some((item) => item.status === "sent");
  const [canPoll, setCanPoll] = useState(() => document.visibilityState !== "hidden" && navigator.onLine !== false);
  useEffect(() => {
    const change = () => setCanPoll(document.visibilityState !== "hidden" && navigator.onLine !== false);
    document.addEventListener("visibilitychange", change); window.addEventListener("online", change); window.addEventListener("offline", change);
    return () => { document.removeEventListener("visibilitychange", change); window.removeEventListener("online", change); window.removeEventListener("offline", change); };
  }, []);
  usePolling(Boolean(report) && canPoll, () => load({ force: true }), history.has_more_newer || history.refresh_after_sequence !== null ? 500 : working ? 1500 : 5000);

  const update = (id, patch) => setPending((items) => items.map((item) => (item.id === id ? { ...item, ...patch } : item)));

  /** True when the server already holds this question (it may save it and still fail the request). */
  const landed = (list, question, before) => Boolean(list?.some((message) => message.role === "user" && !before.has(message.id) && message.body?.trim() === question));

  const ask = useCallback(async (questionText, retryOf = null, resumeKey = null) => {
    const question = questionText.trim();
    const current = reportRef.current;
    if (!question || !current) return null;
    const previous = retryOf ? pendingRef.current.find((item) => item.id === retryOf) : null;
    // The same key lets the server answer a resent question only once. A stopped question asked again is a new question.
    const key = resumeKey ?? (previous && previous.status !== "stopped" ? previous.key : null) ?? crypto.randomUUID();
    sentHere.current.add(key);
    writeAsking([...readAsking(accountScope).filter((item) => item.key !== key), { key, reportId: current.id, question, at: Date.now() }], accountScope);
    if (retryOf) forgetFailed(retryOf, accountScope);
    const localId = `local-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
    const before = new Set(messagesRef.current.map((message) => message.id));
    setPending((items) => [...items.filter((item) => item.id !== retryOf), { id: localId, key, question, startedAt: Date.now(), status: "asking" }]);
    try {
      const result = await request(`/api/v1/sessions/${current.sessionId}/messages`, {
        method: "POST",
        headers: { "Content-Type": "application/json", "Idempotency-Key": key },
        body: JSON.stringify({ document_id: current.id, question }),
      });
      const assistantId = result?.assistant_message?.id ?? null;
      if (accountScopeRef.current !== accountScope) {
        if (assistantId && result?.job?.id) await cancelAnswer(assistantId, result.job.id).catch(() => {});
        return null;
      }
      invalidateQueries(["account", accountScope, "conversation", current.sessionId, current.id]);
      const userId = result?.user_message?.id ?? null;
      if (stopped.current.has(localId)) {
        // The reader pressed Dừng while this was being sent: stop the job the server just queued.
        update(localId, { assistantId, userId });
        if (assistantId && isWorking(result.assistant_message)) await cancelAnswer(assistantId, result.job?.id).catch(() => {});
        await load().catch(() => {});
        return null;
      }
      update(localId, { status: "sent", assistantId, userId, jobId: result?.job?.id ?? null, sentAt: Date.now() });
      await load({ watchIds: [assistantId] }).catch(() => {});
      return result?.assistant_message ?? null;
    } catch (error) {
      if (accountScopeRef.current !== accountScope) return null;
      // The server may have saved the question and then failed (a 500 reads as a network error).
      // Invalidate the earlier GET before checking; a fresh server list is the truth.
      invalidateQueries(["account", accountScope, "conversation", current.sessionId, current.id]);
      const list = await load().catch(() => null);
      if (landed(list, question, before)) { setPending((items) => items.filter((item) => item.id !== localId)); return null; }
      if (stopped.current.has(localId)) return null;
      const fields = errorFields(error);
      // The list loaded, so the server is up: the request failed there, not on the network.
      // (client.js gives a failed fetch no code, only its CLIENT_ERRORS text.)
      if (list && !error.status && !error.code) fields.code = /phản hồi/.test(error.message) ? "CLIENT_TIMEOUT" : "SERVER_ERROR";
      const failed = { id: localId, key, question, startedAt: Date.now(), status: "failed", error: error.message, errorObject: fields };
      setPending((items) => items.map((item) => (item.id === localId ? failed : item)));
      keepFailed(storedFailed(failed, current.id), accountScope);
      return null;
    } finally {
      writeAsking(readAsking(accountScope).filter((item) => item.key !== key), accountScope);
    }
  }, [load, accountScope]);

  /** "Dừng" on a question still being sent, or sent but not listed yet. */
  const stop = useCallback(async (id) => {
    const item = pendingRef.current.find((entry) => entry.id === id);
    if (!item) return;
    stopped.current.add(id);
    update(id, { status: "stopped" });
    if (item.assistantId) {
      await cancelAnswer(item.assistantId, item.jobId).catch(() => {});
      await load().catch(() => {});
    }
  }, [load]);

  /** "Dừng" on an answer the worker is writing. True when a job was stopped. */
  const stopReply = useCallback(async (reply) => {
    const done = await cancelAnswer(reply.id, reply.job_id);
    await load({ force: true, watchIds: [reply.id] }).catch(() => {});
    return done;
  }, [load]);

  const dismiss = useCallback((id) => { forgetFailed(id, accountScope); setPending((items) => items.filter((item) => item.id !== id)); }, [accountScope]);

  // A question still being sent when the page reloaded is sent again, with its own key.
  // Only questions from an earlier page: one sent from this page is still on its way (or done).
  const resumed = useRef(new Set());
  useEffect(() => {
    if (!report || loadedId !== report.id || resumed.current.has(scope)) return;
    resumed.current.add(scope);
    const asked = new Set(messages.filter((message) => message.role === "user").map((message) => message.body?.trim()));
    const mine = readAsking(accountScope).filter((item) => item.reportId === report.id && !sentHere.current.has(item.key));
    writeAsking(readAsking(accountScope).filter((item) => item.reportId !== report.id || sentHere.current.has(item.key)), accountScope);
    mine.filter((item) => !asked.has(item.question) && Date.now() - (item.at ?? 0) < RESUME_WITHIN_MS).forEach((item) => ask(item.question, null, item.key));
  }, [report?.id, loadedId, messages, ask, accountScope]);

  const notes = useMemo(() => pairNotes(messages), [messages]);
  // Each pending item carries its own stop, so the card needs nothing else to offer "Dừng".
  const shown = useMemo(() => pending.map((item) => (item.status === "asking" || item.status === "sent" ? { ...item, stop: () => stop(item.id) } : item)), [pending, stop]);
  const asking = pending.some((item) => item.status === "asking");
  return { notes, pending: shown, loading: Boolean(report && (loading || (!history.loaded && !error))), loadedId, asking, ask, stop, stopReply, dismiss,
    error, hasMore: history.has_more, loadingOlder, olderError, loadOlder,
    refreshing: history.refresh_after_sequence !== null || history.has_more_newer,
    reload: () => load({ force: true, refresh: true }) };
}

function storedFailed(item, reportId) {
  return { id: item.id, key: item.key, reportId, question: item.question, error: item.error ?? "", errorObject: item.errorObject ?? null, at: Date.now() };
}
