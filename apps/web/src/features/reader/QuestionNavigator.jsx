import { useEffect, useId, useLayoutEffect, useRef, useState } from "react";

export const QUESTION_PREVIEW_DELAY = 350;
export function questionIndexAt(y, top, height, count) {
  if (count < 2) return 0;
  const fraction = Math.max(0, Math.min(1, (y - top - 12) / Math.max(1, height - 24)));
  return Math.round(fraction * (count - 1));
}

/** One continuous control: long histories never create overlapping hit targets. */
export function QuestionNavigator({ questions, activeId, onSelect, controls }) {
  const track = useRef(null);
  const tooltip = useRef(null);
  const timer = useRef(null);
  const hideTimer = useRef(null);
  const insidePreview = useRef(false);
  const hovering = useRef(null);
  const dragging = useRef(false);
  const focused = useRef(false);
  const dismissed = useRef(false);
  const [height, setHeight] = useState(400);
  const [tipHeight, setTipHeight] = useState(120);
  const [previewId, setPreviewId] = useState(null);
  const unique = useId();
  const active = Math.max(0, questions.findIndex((q) => q.id === activeId));
  const preview = questions.findIndex((q) => q.id === previewId);
  const shown = preview < 0 ? null : questions[preview];
  const cancel = () => { window.clearTimeout(timer.current); timer.current = null; };
  useEffect(() => () => { window.clearTimeout(timer.current); window.clearTimeout(hideTimer.current); }, []);
  useLayoutEffect(() => {
    const node = track.current;
    if (!node) return undefined;
    const measure = () => { const h = node.getBoundingClientRect().height; if (h > 0) setHeight(h); };
    measure();
    if (typeof ResizeObserver === "undefined") return undefined;
    const observer = new ResizeObserver(measure); observer.observe(node);
    return () => observer.disconnect();
  }, []);
  useLayoutEffect(() => {
    const node = tooltip.current;
    if (!node) return undefined;
    const measure = () => { const next = node.getBoundingClientRect().height; if (next > 0) setTipHeight(next); };
    measure();
    if (typeof ResizeObserver === "undefined") return undefined;
    const observer = new ResizeObserver(measure); observer.observe(node);
    return () => observer.disconnect();
  }, [shown?.id]);
  useEffect(() => {
    if (!shown) return undefined;
    const escape = (event) => {
      if (event.key !== "Escape") return;
      window.clearTimeout(timer.current); window.clearTimeout(hideTimer.current);
      dismissed.current = true; setPreviewId(null);
    };
    document.addEventListener("keydown", escape);
    return () => document.removeEventListener("keydown", escape);
  }, [Boolean(shown)]);
  if (!questions.length) return null;
  const at = (event) => {
    const rect = track.current.getBoundingClientRect();
    return questionIndexAt(event.clientY, rect.top, rect.height || height, questions.length);
  };
  const show = (index, immediate = false) => {
    const id = questions[index].id;
    if (hovering.current === id && !immediate) return;
    hovering.current = id; cancel(); window.clearTimeout(hideTimer.current);
    if (dismissed.current && !immediate) return;
    if (immediate || shown) setPreviewId(id);
    else timer.current = window.setTimeout(() => setPreviewId(id), QUESTION_PREVIEW_DELAY);
  };
  const leave = () => {
    if (dragging.current) return;
    cancel(); hovering.current = null;
    window.clearTimeout(hideTimer.current);
    hideTimer.current = window.setTimeout(() => {
      if (!insidePreview.current) setPreviewId(focused.current && !dismissed.current ? questions[active].id : null);
    }, 150);
  };
  const select = (index, focus = false, instant = false) => onSelect(questions[index].id, instant ? { focus, behavior: "auto" } : { focus });
  const key = (event) => {
    if (event.key === "Escape") { event.preventDefault(); cancel(); dismissed.current = true; setPreviewId(null); return; }
    const base = preview >= 0 ? preview : active;
    const changes = { ArrowDown: 1, ArrowRight: 1, ArrowUp: -1, ArrowLeft: -1, PageDown: 5, PageUp: -5 };
    const next = event.key === "Home" ? 0 : event.key === "End" ? questions.length - 1 : event.key in changes ? Math.max(0, Math.min(questions.length - 1, base + changes[event.key])) : null;
    if (next !== null) { event.preventDefault(); dismissed.current = false; show(next, true); select(next); }
    if (event.key === "Enter" || event.key === " ") { event.preventDefault(); select(base, true); }
  };
  // Dense histories are sampled visually, while pointer/keyboard navigation still reaches every question.
  const slots = Math.max(2, Math.floor((height - 24) / 7));
  const total = Math.min(questions.length, slots);
  const marks = new Set(Array.from({ length: total }, (_, i) => total < 2 ? 0 : Math.round(i * (questions.length - 1) / (total - 1))));
  marks.add(active); if (preview >= 0) marks.add(preview);
  const y = (index) => questions.length < 2 ? height / 2 : 12 + index * Math.max(1, height - 24) / (questions.length - 1);
  const top = Math.max(0, Math.min(height - tipHeight, y(preview) - 34));
  return <nav className="rd-question-navigator" aria-label="Mốc câu hỏi">
    <div ref={track} className="rd-question-track" role="slider" tabIndex={0} aria-label="Đi đến câu hỏi" aria-orientation="vertical"
      aria-valuemin={1} aria-valuemax={questions.length} aria-valuenow={active + 1} aria-valuetext={`Câu hỏi ${active + 1} trên ${questions.length}: ${questions[active].text}`} aria-controls={controls} aria-describedby={`${unique}-help${shown ? ` ${unique}-preview` : ""}`}
      onKeyDown={key}
      onFocus={() => { focused.current = true; dismissed.current = false; show(active, true); }}
      onBlur={() => { focused.current = false; cancel(); if (!insidePreview.current) setPreviewId(null); }}
      onPointerEnter={(event) => { dismissed.current = false; show(at(event)); }}
      onPointerMove={(event) => { const index = at(event); show(index, dragging.current); if (dragging.current) select(index, false, true); }}
      onPointerLeave={leave}
      onPointerDown={(event) => {
        if (event.button !== undefined && event.button !== 0) return;
        event.preventDefault(); dragging.current = true; dismissed.current = false;
        track.current.focus({ preventScroll: true }); track.current.setPointerCapture?.(event.pointerId);
        show(at(event), true);
      }}
      onPointerUp={(event) => { if (!dragging.current) return; dragging.current = false; select(at(event)); track.current.releasePointerCapture?.(event.pointerId); }}
      onPointerCancel={() => { dragging.current = false; cancel(); setPreviewId(null); }}>
      <span className="rd-question-spine" aria-hidden="true" />
      {[...marks].sort((a, b) => a - b).map((index) => <i key={questions[index].id} className={`rd-question-tick${index === active ? " active" : ""}${index === preview ? " preview" : ""}`} style={{ top: y(index) }} aria-hidden="true" />)}
    </div>
    {shown && <div ref={tooltip} id={`${unique}-preview`} className={`rd-question-preview${height < 140 ? " compact" : ""}${height < 80 ? " very-compact" : ""}`} role="tooltip" style={{ top, maxHeight: Math.min(220, height) }}
      onPointerEnter={() => { insidePreview.current = true; window.clearTimeout(hideTimer.current); }}
      onPointerLeave={() => { insidePreview.current = false; leave(); }}><span>Câu hỏi {preview + 1} <small>/ {questions.length}</small></span><p>{shown.text}</p><small>Bấm để đến câu hỏi</small></div>}
    <span id={`${unique}-help`} className="rd-sr">Rê chuột để xem câu hỏi, bấm hoặc kéo để di chuyển. Dùng phím lên, xuống, Home, End; Enter để đọc câu hỏi. Các mốc đại diện cho phần lịch sử đã tải.</span>
  </nav>;
}
