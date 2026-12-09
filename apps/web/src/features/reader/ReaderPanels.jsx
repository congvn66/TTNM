import { forwardRef, useEffect, useImperativeHandle, useLayoutEffect, useRef, useState } from "react";
import { useScopedState } from "../../shared/hooks/useScopedState.js";
import { Icon } from "./Icon.jsx";

const QUERY = "(max-width: 700px)";
/** Both viewers stay mounted: changing a mobile tab must not fetch/reopen a file. */
export const ReaderPanels = forwardRef(function ReaderPanels({ scope, document: source, conversation, busy = false }, ref) {
  const [compact, setCompact] = useState(() => Boolean(window.matchMedia?.(QUERY).matches));
  const [mode, setMode] = useScopedState(scope, "document");
  const documentPanel = useRef(null);
  const focusDocument = useRef(false);
  useEffect(() => {
    const media = window.matchMedia?.(QUERY);
    if (!media) return undefined;
    const changed = () => setCompact(media.matches);
    changed(); media.addEventListener?.("change", changed);
    return () => media.removeEventListener?.("change", changed);
  }, []);
  useImperativeHandle(ref, () => ({ showDocument: ({ focus = false } = {}) => {
    if (!compact) return;
    focusDocument.current = focus; setMode("document");
  } }), [compact, setMode]);
  useLayoutEffect(() => {
    if (compact && mode === "document" && focusDocument.current) {
      documentPanel.current?.focus({ preventScroll: true }); focusDocument.current = false;
    }
  }, [compact, mode]);
  const key = (event) => {
    if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
    event.preventDefault();
    const next = event.key === "Home" ? "document" : event.key === "End" ? "chat" : mode === "document" ? "chat" : "document";
    setMode(next); document.getElementById(`rd-tab-${next}`)?.focus();
  };
  return <>
    {compact && <div className="rd-reader-tabs" role="tablist" aria-label="Không gian tài liệu" onKeyDown={key}>
      <button id="rd-tab-document" type="button" role="tab" aria-selected={mode === "document"} aria-controls="rd-panel-document" tabIndex={mode === "document" ? 0 : -1} onClick={() => setMode("document")}><Icon name="file" size={17} />Tài liệu</button>
      <button id="rd-tab-chat" type="button" role="tab" aria-selected={mode === "chat"} aria-controls="rd-panel-chat" tabIndex={mode === "chat" ? 0 : -1} onClick={() => setMode("chat")}><Icon name="message" size={17} />Hỏi đáp{busy && <span className="rd-spinner small" aria-label="Đang trả lời" />}</button>
    </div>}
    <main className="rd-work" id="main-content" data-compact={compact}>
      <div ref={documentPanel} className="rd-stage-wrap" id="rd-panel-document" role={compact ? "tabpanel" : undefined} aria-labelledby={compact ? "rd-tab-document" : undefined} hidden={compact && mode !== "document"} tabIndex={compact ? 0 : -1}>{source}</div>
      <aside className="rd-notes" id="rd-panel-chat" role={compact ? "tabpanel" : undefined} aria-label={compact ? undefined : "Câu trả lời"} aria-labelledby={compact ? "rd-tab-chat" : undefined} hidden={compact && mode !== "chat"}>{conversation}</aside>
    </main>
  </>;
});
