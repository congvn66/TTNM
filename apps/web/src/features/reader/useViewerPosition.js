import { useCallback, useLayoutEffect, useRef } from "react";

export const scrollPosition = (node) => ({
  x: node.scrollWidth > node.clientWidth ? node.scrollLeft / (node.scrollWidth - node.clientWidth) : 0,
  y: node.scrollHeight > node.clientHeight ? node.scrollTop / (node.scrollHeight - node.clientHeight) : 0,
});
export function restoreScrollPosition(node, value) {
  const fraction = (part) => Math.max(0, Math.min(1, Number.isFinite(part) ? part : 0));
  node.scrollLeft = fraction(value?.x) * Math.max(0, node.scrollWidth - node.clientWidth);
  node.scrollTop = fraction(value?.y) * Math.max(0, node.scrollHeight - node.clientHeight);
}

/** Save layout metadata only, after content exists. Hidden panels cannot overwrite the last view. */
export function useViewerPosition({ memory, kind, initial, scrollRef, ready, priority = false, capture, restore }) {
  const pending = useRef(initial);
  const latest = useRef(null);
  const lastSaved = useRef(0);
  latest.current = { ready, priority, capture, restore };
  const remember = useCallback((force = false) => {
    const node = scrollRef.current;
    const state = latest.current;
    if (!memory || !state.ready || pending.current || !node?.clientWidth || !node.clientHeight) return;
    const now = Date.now();
    if (!force && now - lastSaved.current < 120) return;
    const value = state.capture(node);
    if (value) { memory.patch({ [kind]: value }); lastSaved.current = now; }
  }, [memory, kind, scrollRef]);
  const attempt = useCallback(() => {
    const node = scrollRef.current;
    const state = latest.current;
    if (state.priority) pending.current = null;
    if (!state.ready || !node?.clientWidth || !node.clientHeight) return;
    if (pending.current && state.restore(node, pending.current) !== false) pending.current = null;
    remember(true);
  }, [remember, scrollRef]);
  useLayoutEffect(attempt);
  useLayoutEffect(() => {
    const node = scrollRef.current;
    if (!node || typeof ResizeObserver === "undefined") return undefined;
    const observer = new ResizeObserver(attempt); observer.observe(node);
    return () => observer.disconnect();
  }, [attempt, scrollRef]);
  useLayoutEffect(() => () => remember(true), [remember]);
  return { onScroll: () => remember(), remember: () => remember(true) };
}
