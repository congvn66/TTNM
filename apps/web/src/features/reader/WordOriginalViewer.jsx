import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { API, request } from "../../shared/api/client.js";
import { Icon } from "./Icon.jsx";
import { loadDocumentBytes } from "./documentBytes.js";
import {
  restoreScrollPosition,
  scrollPosition,
  useViewerPosition,
} from "./useViewerPosition.js";

const normalize = (text) =>
  String(text ?? "")
    .normalize("NFC")
    .replace(/\s+/g, " ")
    .trim();
export const WORD_FRAME_HTML = `<!doctype html><html lang="vi"><head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src data: blob:; font-src data: blob:; base-uri 'none'; form-action 'none'"></head><body style="margin:0"><div id="word-content"></div></body></html>`;
const frameStyle = `html,body{margin:0;padding:0;background:#e9e9e7}.sl-word-wrapper{padding:24px!important}.sl-word{box-shadow:0 2px 12px #00000016!important}.sl-source-highlight{outline:2px solid #d49a00!important;outline-offset:2px;background-color:#fff0acb8!important}a{pointer-events:none}body{overflow:hidden}`;

/** Use structural position only if the original text agrees; ambiguous matches never guess. */
export function findWordSource(doc, region) {
  const origin = region?.origins?.find((item) =>
    ["docx_block", "docx_table_cell"].includes(item.type),
  );
  if (!origin) return null;
  const articles = [...doc.querySelectorAll("section.sl-word > article")];
  const blocks = articles.flatMap((article) =>
    [...article.children].filter((node) =>
      ["P", "TABLE"].includes(node.tagName),
    ),
  );
  const exact = (node) =>
    node &&
    normalize(node.textContent) === normalize(region.text ?? region.value);
  let candidate = blocks[origin.block_index];
  if (origin.type === "docx_block") {
    const matches = blocks.filter(
      (node) => node.tagName === "P" && exact(node),
    );
    // A page break can split one OOXML paragraph into two rendered paragraphs.
    // An ordinal plus repeated text is therefore insufficient to prove a location.
    return matches.length === 1 ? matches[0] : null;
  }
  const tables = blocks.filter((node) => node.tagName === "TABLE");
  candidate = tables[origin.table_index];
  if (candidate) {
    const grid = new Map();
    [...candidate.rows].slice(0, origin.row).forEach((row, rowIndex) => {
      let column = 1;
      for (const cell of row.cells) {
        while (grid.has(`${rowIndex + 1}:${column}`)) column += 1;
        for (
          let r = rowIndex + 1;
          r <= Math.min(origin.row, rowIndex + cell.rowSpan);
          r += 1
        )
          for (
            let c = column;
            c <= Math.min(origin.column, column + cell.colSpan - 1);
            c += 1
          )
            grid.set(`${r}:${c}`, cell);
        column += cell.colSpan;
      }
    });
    const cell = grid.get(`${origin.row}:${origin.column}`);
    if (exact(cell)) return cell;
  }
  const matches = tables
    .flatMap((table) => [...table.querySelectorAll("td,th")])
    .filter(exact);
  return matches.length === 1 ? matches[0] : null;
}

export function WordOriginalViewer({
  report,
  focus,
  onClearFocus,
  memory = null,
}) {
  const scope = JSON.stringify([
    memory?.scope,
    report.sessionId,
    report.id,
    report.version_id ?? report.id,
    report.sha256 ?? "",
  ]);
  const base = `/api/v1/sessions/${encodeURIComponent(report.sessionId)}/documents/${encodeURIComponent(report.id)}`;
  const initial = useMemo(() => memory?.read().wordOriginal ?? null, [memory]);
  const scrollRef = useRef(null),
    frameRef = useRef(null),
    pageWidth = useRef(794);
  const [attempt, setAttempt] = useState(0),
    [ready, setReady] = useState(false),
    [layoutReady, setLayoutReady] = useState(false),
    [error, setError] = useState("");
  const [zoom, setZoom] = useState(initial?.zoom ?? 1),
    [fit, setFit] = useState(initial?.fit ?? true);
  const [region, setRegion] = useState(null),
    [citationStatus, setCitationStatus] = useState("idle");
  const [citationAttempt, setCitationAttempt] = useState(0);
  const position = useViewerPosition({
    memory,
    kind: "wordOriginal",
    initial,
    scrollRef,
    ready: ready && layoutReady,
    priority: Boolean(focus?.source_region_id),
    capture: (node) => ({ ...scrollPosition(node), zoom, fit }),
    restore: restoreScrollPosition,
  });

  useEffect(() => {
    const controller = new AbortController();
    let current = true;
    setReady(false);
    setLayoutReady(false);
    setError("");
    const render = async () => {
      try {
        const [bytes, renderer] = await Promise.all([
          loadDocumentBytes(report, {
            signal: controller.signal,
            force: attempt > 0,
          }),
          import("docx-preview"),
        ]);
        if (!current) return;
        const frame = frameRef.current,
          doc = frame?.contentDocument;
        if (!doc?.getElementById("word-content"))
          throw new Error("WORD_FRAME_NOT_READY");
        // The isolated frame has no scripts, connections, external images or altChunk HTML.
        doc.getElementById("word-styles")?.remove();
        const styles = doc.createElement("div");
        styles.id = "word-styles";
        doc.body.prepend(styles);
        await renderer.renderAsync(
          bytes,
          doc.getElementById("word-content"),
          styles,
          {
            className: "sl-word",
            inWrapper: true,
            ignoreWidth: false,
            ignoreHeight: false,
            ignoreFonts: false,
            breakPages: true,
            ignoreLastRenderedPageBreak: false,
            renderHeaders: true,
            renderFooters: true,
            renderFootnotes: true,
            renderEndnotes: true,
            renderComments: false,
            renderAltChunks: false,
            useBase64URL: true,
          },
        );
        if (!current || controller.signal.aborted) return;
        const style = doc.createElement("style");
        style.textContent = frameStyle;
        doc.head.append(style);
        for (const node of doc.querySelectorAll("a")) {
          node.removeAttribute("href");
          node.removeAttribute("target");
        }
        for (const node of doc.querySelectorAll(
          "script,iframe,object,embed,form",
        ))
          node.remove();
        await doc.fonts?.ready;
        if (!current || controller.signal.aborted) return;
        pageWidth.current = Math.max(
          1,
          ...[...doc.querySelectorAll("section.sl-word")].map(
            (page) => page.getBoundingClientRect().width || 794,
          ),
        );
        setReady(true);
      } catch (failure) {
        if (current && failure?.name !== "AbortError")
          setError("Chưa mở được bản xem Word. Hãy thử lại hoặc tải tệp gốc.");
      }
    };
    // srcdoc is loaded by the browser before the file/renderer promises resolve in normal use.
    // Also listen for load to handle a slow frame without turning it into a permanent error.
    const frame = frameRef.current;
    const start = () => {
      if (current) render();
    };
    if (frame?.contentDocument?.getElementById("word-content")) start();
    else frame?.addEventListener("load", start, { once: true });
    const revoke = (event) => {
      if (
        event.type === "sourcelens:document-deleted" &&
        (event.detail?.documentId ?? event.detail?.document_id) !== report.id
      )
        return;
      current = false;
      controller.abort();
      setReady(false);
      setLayoutReady(false);
      setError("Phiên truy cập đã thay đổi. Mở lại tài liệu để tiếp tục.");
      if (frame) frame.srcdoc = WORD_FRAME_HTML;
    };
    window.addEventListener("sourcelens:identity-changed", revoke);
    window.addEventListener("sourcelens:document-deleted", revoke);
    return () => {
      current = false;
      controller.abort();
      frame?.removeEventListener("load", start);
      window.removeEventListener("sourcelens:identity-changed", revoke);
      window.removeEventListener("sourcelens:document-deleted", revoke);
    };
  }, [scope, attempt]);

  useLayoutEffect(() => {
    if (!ready) return undefined;
    const resize = () => {
      const frame = frameRef.current,
        doc = frame?.contentDocument,
        wrapper = doc?.querySelector(".sl-word-wrapper");
      const width = scrollRef.current?.clientWidth;
      if (!wrapper || !width) return;
      const previousPosition = layoutReady
        ? scrollPosition(scrollRef.current)
        : null;
      const scale = fit
        ? Math.max(0.2, Math.min(1.5, (width - 32) / (pageWidth.current + 48)))
        : zoom;
      if (fit && Math.abs(scale - zoom) > 0.001) setZoom(scale);
      wrapper.style.zoom = String(scale);
      frame.style.width = `${Math.max(width, (pageWidth.current + 48) * scale)}px`;
      frame.style.height = "1px";
      frame.style.height = `${Math.max(100, doc.documentElement.scrollHeight, doc.body.scrollHeight) + 2}px`;
      if (previousPosition)
        restoreScrollPosition(scrollRef.current, previousPosition);
      setLayoutReady(true);
    };
    resize();
    const observer =
      typeof ResizeObserver !== "undefined" ? new ResizeObserver(resize) : null;
    observer?.observe(scrollRef.current);
    return () => observer?.disconnect();
  }, [ready, zoom, fit, layoutReady]);

  useEffect(() => {
    if (!focus?.source_region_id) {
      setRegion(null);
      setCitationStatus("idle");
      return undefined;
    }
    const controller = new AbortController();
    setCitationStatus("loading");
    setRegion(null);
    request(
      `${base}/source-regions/${encodeURIComponent(focus.source_region_id)}`,
      { signal: controller.signal },
    )
      .then((value) => {
        if (controller.signal.aborted) return;
        if (
          value.id !== focus.source_region_id ||
          (report.version_id &&
            value.document_version_id &&
            value.document_version_id !== report.version_id)
        )
          throw new Error("WORD_SOURCE_MISMATCH");
        setRegion(value);
        setCitationStatus("verified");
      })
      .catch((failure) => {
        if (!controller.signal.aborted && failure?.name !== "AbortError")
          setCitationStatus("error");
      });
    return () => controller.abort();
  }, [scope, base, focus?.source_region_id, focus?.nonce, citationAttempt]);

  useEffect(() => {
    const doc = frameRef.current?.contentDocument;
    for (const node of doc?.querySelectorAll(".sl-source-highlight") ?? [])
      node.classList.remove("sl-source-highlight");
    if (!ready || !region || !doc) return;
    const target = findWordSource(doc, region);
    if (!target) {
      setCitationStatus("unlocated");
      return;
    }
    target.classList.add("sl-source-highlight");
    setCitationStatus("ready");
    const root = scrollRef.current;
    root.scrollTop +=
      frameRef.current.getBoundingClientRect().top -
      root.getBoundingClientRect().top +
      target.getBoundingClientRect().top -
      40;
  }, [ready, region, zoom]);

  return (
    <div className="rd-native rd-word-original">
      <header className="rd-native-toolbar">
        <div className="rd-native-file">
          <span className="rd-format-mark docx">W</span>
          <div>
            <b title={report.file_name}>{report.file_name}</b>
            <small>Word · Bản gốc</small>
          </div>
        </div>
        <div className="rd-native-tools">
          <a
            className="rd-button"
            href={new URL(`${base}/file`, API).href}
            download={report.file_name}
          >
            <Icon name="file" size={15} />
            Tải tệp gốc
          </a>
        </div>
      </header>
      <div className="rd-text-controls" role="group" aria-label="Hiển thị Word">
        <button
          className="rd-button"
          type="button"
          aria-pressed={fit}
          onClick={() => setFit(true)}
        >
          Vừa chiều rộng
        </button>
        <label>
          Thu phóng
          <select
            aria-label="Thu phóng Word"
            value={fit ? "fit" : String(zoom)}
            onChange={(event) => {
              position.remember();
              setFit(false);
              setZoom(Number(event.target.value));
            }}
          >
            {fit && <option value="fit">{Math.round(zoom * 100)}%</option>}
            {[0.5, 0.75, 1, 1.25, 1.5, 2].map((value) => (
              <option key={value} value={String(value)}>
                {value * 100}%
              </option>
            ))}
          </select>
        </label>
        {focus?.source_region_id && (
          <button type="button" className="rd-button" onClick={onClearFocus}>
            Bỏ chọn căn cứ
          </button>
        )}
      </div>
      {citationStatus === "loading" && (
        <p className="rd-native-refresh" role="status">
          Đang mở căn cứ trong tài liệu gốc…
        </p>
      )}
      {["error", "unlocated"].includes(citationStatus) && (
        <div className="rd-native-refresh" role="status">
          <span>
            {citationStatus === "unlocated"
              ? "Đã xác minh căn cứ nhưng chưa định vị chắc chắn trên bản xem gốc."
              : "Chưa mở được vị trí căn cứ."}
            {region?.text && <q>{region.text}</q>}
          </span>
          <button
            className="rd-button"
            type="button"
            onClick={() => setCitationAttempt((value) => value + 1)}
          >
            Thử lại
          </button>
        </div>
      )}
      {error && (
        <div className="rd-native-state error" role="alert">
          <p>{error}</p>
          <button
            className="rd-button"
            type="button"
            onClick={() => setAttempt((value) => value + 1)}
          >
            Thử mở lại
          </button>
        </div>
      )}
      {!ready && !error && (
        <div className="rd-native-loading" role="status">
          <span className="rd-spinner" aria-hidden="true" />
          Đang mở bản Word gốc…
        </div>
      )}
      <div
        ref={scrollRef}
        className="rd-word-scroll"
        role="region"
        aria-label="Tài liệu Word gốc"
        tabIndex={0}
        onScroll={position.onScroll}
      >
        <iframe
          ref={frameRef}
          title={`Bản gốc ${report.file_name}`}
          className="rd-word-frame"
          sandbox="allow-same-origin"
          srcDoc={WORD_FRAME_HTML}
          style={{ visibility: ready ? "visible" : "hidden" }}
        />
      </div>
    </div>
  );
}
