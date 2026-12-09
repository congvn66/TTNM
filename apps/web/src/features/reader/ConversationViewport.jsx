import { useId, useLayoutEffect, useMemo, useRef, useState } from "react";
import { Icon } from "./Icon.jsx";
import { QuestionNavigator } from "./QuestionNavigator.jsx";
import { scrollBehavior } from "./format.js";

const working = (entry) => entry.kind === "pending"
  ? ["asking", "sent"].includes(entry.item.status)
  : entry.note.reply?.status === "processing" || entry.note.reply?.structured_answer?.presentation === "processing_v1";

function visibleAnchor(node) {
  const top = node.getBoundingClientRect().top;
  const item = [...node.querySelectorAll("[data-turn-id]")].find((child) => child.getBoundingClientRect().bottom > top);
  return item ? { id: item.dataset.turnId, offset: item.getBoundingClientRect().top - top } : null;
}

/** Owns scroll only. The server/hook still owns every message and its status. */
export function ConversationViewport({ entries, loading, error, onRetry, hasMore, loadingOlder, olderError, onLoadOlder, children, memory = null }) {
  const scroll = useRef(null);
  const turnNodes = useRef(new Map());
  const questionNodes = useRef([]);
  const before = useRef(null);
  const restoration = useRef(memory?.read().chat ?? null);
  const rememberRef = useRef(null);
  const restoreRef = useRef(null);
  const lastRemembered = useRef(0);
  const following = useRef(true);
  const anchor = useRef(null);
  const [unread, setUnread] = useState(false);
  const [activeId, setActiveId] = useState(null);
  const historyId = useId();
  const questions = useMemo(() => entries.flatMap((entry) => {
    const text = entry.kind === "pending" ? entry.item.question : entry.note.question?.body;
    return text?.trim() ? [{ id: entry.id, text: text.trim() }] : [];
  }), [entries]);
  const updateActive = () => {
    const node = scroll.current;
    if (!node) return;
    const items = questionNodes.current;
    const edge = node.scrollTop + 32;
    let low = 0; let high = items.length - 1; let chosen = 0;
    while (low <= high) {
      const middle = Math.floor((low + high) / 2);
      if (items[middle].offsetTop <= edge) { chosen = middle; low = middle + 1; }
      else high = middle - 1;
    }
    if (items[chosen]) setActiveId(items[chosen].dataset.turnId);
    return items[chosen] ?? null;
  };
  const jumpToQuestion = (id, { focus = false, behavior = scrollBehavior() } = {}) => {
    const node = scroll.current;
    const item = turnNodes.current.get(id);
    if (!item) return;
    node.scrollTo({ top: item.offsetTop - 12, behavior });
    following.current = id === questions.at(-1)?.id; setActiveId(id);
    if (following.current) setUnread(false);
    if (focus) item.focus({ preventScroll: true });
  };
  const [retrying, setRetrying] = useState(false);
  const [notice, setNotice] = useState("");
  const [positionNote, setPositionNote] = useState("");
  restoreRef.current = () => {
    const node = scroll.current;
    const saved = restoration.current;
    if (!saved || !node || !node.clientHeight || loading) return false;
    const item = turnNodes.current.get(saved.anchorId);
    if (item) node.scrollTop = Math.max(0, item.offsetTop - saved.offset);
    else { node.scrollTop = 0; if (saved.anchorId) setPositionNote("Đang hiển thị phần hội thoại gần nhất."); }
    const arrived = Boolean(saved.tailId && entries.at(-1)?.id !== saved.tailId);
    following.current = Boolean(saved.following) && !arrived;
    setUnread(Boolean(saved.unread || arrived));
    restoration.current = null;
    updateActive();
    return true;
  };
  rememberRef.current = (force = false) => {
    const node = scroll.current;
    if (!memory || !node?.clientHeight || restoration.current) return;
    const now = Date.now();
    if (!force && now - lastRemembered.current < 120) return;
    lastRemembered.current = now;
    const item = updateActive();
    memory.patch({ chat: { anchorId: item?.dataset.turnId ?? null,
      offset: item ? item.offsetTop - node.scrollTop : 0, top: node.scrollTop,
      following: following.current, unread, tailId: entries.at(-1)?.id ?? null } });
  };
  useLayoutEffect(() => {
    const node = scroll.current;
    if (!node || typeof ResizeObserver === "undefined") return undefined;
    const observer = new ResizeObserver(() => restoreRef.current?.()); observer.observe(node);
    return () => observer.disconnect();
  }, []);
  useLayoutEffect(() => () => rememberRef.current?.(true), [memory]);
  const latest = () => {
    const node = scroll.current;
    const last = node?.querySelector("[data-turn-id]:last-child") ?? [...(node?.querySelectorAll("[data-turn-id]") ?? [])].at(-1);
    if (node) node.scrollTo({ top: last ? last.offsetTop - 12 : node.scrollHeight, behavior: scrollBehavior() });
    following.current = true; setUnread(false);
  };
  useLayoutEffect(() => {
    const node = scroll.current;
    if (!node) return;
    turnNodes.current = new Map([...node.querySelectorAll("[data-turn-id]")].map((item) => [item.dataset.turnId, item]));
    questionNodes.current = questions.map((question) => turnNodes.current.get(question.id)).filter(Boolean);
    const current = entries.map((entry) => ({ id: entry.id, pending: entry.kind === "pending", working: working(entry) }));
    if (restoration.current && current.some((entry) => entry.pending && entry.working && !before.current?.some((old) => old.id === entry.id))) restoration.current = null;
    const restored = restoreRef.current?.();
    if (restored || restoration.current) { before.current = current; return; }
    if (anchor.current && !loadingOlder) {
      const saved = anchor.current;
      const item = [...node.querySelectorAll("[data-turn-id]")].find((child) => child.dataset.turnId === saved.id);
      if (item) {
        node.scrollTop += item.getBoundingClientRect().top - node.getBoundingClientRect().top - saved.offset;
        if (!hasMore && document.activeElement === document.body) item.focus({ preventScroll: true });
      }
      anchor.current = null;
      setNotice("Đã tải thêm tin nhắn trước.");
    } else if (before.current) {
      const old = new Map(before.current.map((entry) => [entry.id, entry]));
      const lastKnown = current.reduce((index, entry, position) => old.has(entry.id) ? position : index, -1);
      const added = current.filter((entry, index) => !old.has(entry.id) && index > lastKnown);
      const finished = current.some((entry) => old.get(entry.id)?.working && !entry.working);
      if (added.some((entry) => entry.pending)) {
        node.scrollTo({ top: node.scrollHeight, behavior: scrollBehavior() });
        following.current = true; setUnread(false);
      } else if (added.length || finished) {
        if (following.current) latest();
        else setUnread(true);
      }
    }
    before.current = current;
    updateActive();
  }, [entries, loadingOlder, hasMore, loading]);

  const older = async () => {
    if (!scroll.current || loadingOlder) return;
    anchor.current = visibleAnchor(scroll.current);
    following.current = false; setNotice("");
    try {
      const loaded = await onLoadOlder();
      if (!loaded) anchor.current = null;
    } catch { anchor.current = null; }
  };
  const retry = async () => {
    if (retrying) return;
    setRetrying(true);
    try { await onRetry(); } catch { /* the hook exposes the actionable error */ }
    finally { setRetrying(false); }
  };
  return <div className={`rd-conversation-body${questions.length ? " has-question-index" : ""}`}>
    <div className="rd-notes-scroll" ref={scroll} id={historyId} role="region" aria-label="Lịch sử hỏi đáp" tabIndex={0}
      onScroll={() => {
        const node = scroll.current;
        following.current = node.scrollHeight - node.scrollTop - node.clientHeight < 96;
        if (following.current) setUnread(false);
        if (anchor.current && loadingOlder) anchor.current = visibleAnchor(node);
        updateActive(); rememberRef.current?.();
      }}>
      {loading && !entries.length && <div className="rd-history-loading" role="status"><span className="rd-spinner" aria-hidden="true" /><span>Đang tải cuộc trò chuyện…</span><div aria-hidden="true"><i /><i /><i /></div></div>}
      {error && <div className="rd-history-error" role="status"><Icon name="message" size={19} /><div><strong>Chưa tải được cuộc trò chuyện</strong><p>{entries.length ? "Các tin nhắn đang có và câu hỏi bạn đang soạn vẫn được giữ lại." : "Câu hỏi bạn đang soạn vẫn được giữ lại. Hãy kiểm tra kết nối và thử lại."}</p></div><button type="button" className="rd-button" onClick={retry} disabled={retrying}>{retrying ? "Đang thử lại…" : "Thử lại"}</button></div>}
      {(hasMore || olderError) && <div className="rd-history-older"><button type="button" className="rd-button" onClick={older} disabled={loadingOlder}>{loadingOlder && <span className="rd-spinner" aria-hidden="true" />}{loadingOlder ? "Đang tải tin nhắn…" : "Xem tin nhắn trước"}</button>{olderError && <p role="status">Chưa tải được tin nhắn trước. Bạn có thể thử lại.</p>}</div>}
      {positionNote && <p className="rd-history-position" role="status">{positionNote}</p>}
      {children}
    </div>
    {questions.length > 0 && <QuestionNavigator questions={questions} activeId={activeId} onSelect={jumpToQuestion} controls={historyId} />}
    {unread && <button type="button" className="rd-new-messages rd-button" onClick={latest}><Icon name="arrowDown" size={16} />Tin nhắn mới</button>}
    <span className="rd-sr" role="status">{notice}</span>
  </div>;
}
