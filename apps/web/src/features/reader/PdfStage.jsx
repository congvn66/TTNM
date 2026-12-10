import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import workerUrl from "pdfjs-dist/build/pdf.worker.min.mjs?url";
import { loadDocumentBytes } from "./documentBytes.js";
import { cellBands, clampBox, quoteBoxes, textRunBoxes } from "./pdfHighlight.js";
import { FormulaLine, InputTag, partColor, partInk, peekProps } from "./Calc.jsx";
import { readableFormula } from "./formulaView.js";
import { cellName, cellNumber, cellRange, cellUnsure, isNumberCell, neighbourCell, pageChartLabels, pageProse, pageTables, summarizeSelection } from "./cells.js";
import { differsFromReading, formatNumber as formatValue, scrollBehavior, valueWithUnit } from "./format.js";
import { Icon } from "./Icon.jsx";
import { restoreScrollPosition, scrollPosition, useViewerPosition } from "./useViewerPosition.js";

const SHOW_READ_KEY = "sourcelens-show-read-v1";
const PAD = 3; // the cell fill reaches a little past the digits so none touch the edge
// Zoom limits. A two-page spread on a phone needs less than 40% to fit the width.
const MIN_SCALE = 0.25;
const MAX_SCALE = 3;
const BADGE = 7;

const overlaps = (a, b) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;
/**
 * Where a "?" or "!" badge goes beside a number: left of it, else right, else above a corner,
 * at the first spot that covers no other number or printed text. Above the right corner when all are taken.
 */
function badgeSpot(r, obstacles) {
  const mid = r.y + r.h / 2;
  const spots = [[r.x - BADGE - 2, mid], [r.x + r.w + BADGE + 2, mid], [r.x + r.w + 1, r.y - BADGE + 2], [r.x - 1, r.y - BADGE + 2]];
  const others = obstacles.filter((box) => !overlaps(box, r));
  const free = spots.find(([cx, cy]) => !others.some((box) => overlaps(box, { x: cx - BADGE, y: cy - BADGE, w: BADGE * 2, h: BADGE * 2 })));
  return free ?? spots[2];
}

/** Show the PDF's own text only when it is written differently from the value, e.g. "(1.234)" read as -1.234. */
function showRaw(focus) {
  // Units are words ("470 đồng"): only digits, signs and brackets are compared.
  const plain = (text) => String(text ?? "").replace(/[\s.,\p{L}]/gu, "");
  return Boolean(focus.raw && focus.value && plain(focus.raw) !== plain(focus.value));
}

function Thumb({ pdf, number, active, marked, onOpen }) {
  const canvasRef = useRef(null);
  const buttonRef = useRef(null);
  const [visible, setVisible] = useState(false);
  useEffect(() => {
    const node = buttonRef.current;
    if (!node || typeof IntersectionObserver === "undefined") { setVisible(true); return undefined; }
    setVisible(false);
    const observer = new IntersectionObserver((entries) => {
      if (entries.some((entry) => entry.isIntersecting)) { setVisible(true); observer.disconnect(); }
    }, { root: node.closest(".rd-rail"), rootMargin: "160px" });
    observer.observe(node);
    return () => observer.disconnect();
  }, [pdf, number]);
  useEffect(() => {
    if (!visible) return undefined;
    let cancelled = false;
    let renderTask;
    pdf.getPage(number).then((page) => {
      if (cancelled || !canvasRef.current) return;
      const base = page.getViewport({ scale: 1 });
      const viewport = page.getViewport({ scale: 64 / base.width });
      const canvas = canvasRef.current;
      canvas.width = Math.floor(viewport.width);
      canvas.height = Math.floor(viewport.height);
      renderTask = page.render({ canvasContext: canvas.getContext("2d"), viewport });
      renderTask.promise.catch(() => {});
    }).catch(() => {});
    return () => { cancelled = true; renderTask?.cancel(); };
  }, [pdf, number, visible]);
  return <button ref={buttonRef} type="button" className={`rd-thumb${active ? " active" : ""}`} onClick={() => onOpen(number)} aria-label={`Trang ${number}`} aria-current={active ? "page" : undefined}>
    <canvas ref={canvasRef} aria-hidden="true" />
    <span>{number}{marked && <i title="Có số trong câu trả lời" aria-label="có số trong câu trả lời" />}</span>
  </button>;
}

const ARROWS = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };

/**
 * Every extracted table cell as a real control over the page: an invisible
 * ARIA grid (one Tab stop, arrows inside), tap to open its card, drag or
 * Shift+click to select. The PDF itself stays an image underneath.
 */
function CellLayer({ tables, size, page, openKey, selection, selectMode, picking, pickHover, onPickHover, onPickChoose, onOpen, onSelect, onAnnounce, onBlank, onDenseTap }) {
  const lastPointer = useRef("mouse");
  // One Tab stop per table: the cell last visited in it, else its first cell.
  const [roving, setRovingMap] = useState({});
  const anchor = useRef(null);
  const drag = useRef(null);
  const suppress = useRef(false);
  const [band, setBand] = useState(null);
    // Extraction boxes hug the digits; a few pixels more make them easy to hit.
  // On touch a cell is at least 24 px tall (WCAG 2.5.8), but never reaches into the next row of its table.
  // pitch is the distance to the nearest row: below 24 px no box can be both big and separate.
  const pitch = useRef(new Map());
  const room = useMemo(() => {
    const out = new Map();
    pitch.current = new Map();
    if (typeof window === "undefined" || !window.matchMedia?.("(pointer: coarse)").matches) return out;
    for (const table of tables) {
      const middles = table.rows.map((row) => row.reduce((acc, cell) => { const b = clampBox(cell.bbox); return acc + (b[1] + b[3]) / 2; }, 0) / row.length * size.height);
      table.rows.forEach((row, i) => {
        const gap = Math.min(...[middles[i - 1], middles[i + 1]].filter((y) => y != null).map((y) => Math.abs(y - middles[i])), Infinity);
        row.forEach((cell) => { out.set(cell.evidence_key, Math.min(24, Number.isFinite(gap) ? gap - 2 : 24)); pitch.current.set(cell.evidence_key, gap); });
      });
    }
    return out;
  }, [tables, size]);
  const box = (cell) => {
    const [x0, y0, x1, y1] = clampBox(cell.bbox);
    const height = Math.max((y1 - y0) * size.height + 6, room.get(cell.evidence_key) ?? 0);
    const middle = (y0 + y1) / 2 * size.height;
    return { left: x0 * size.width - 4, top: middle - height / 2, width: (x1 - x0) * size.width + 8, height };
  };
  const all = tables.flatMap((table) => table.cells);
  const tableOf = (key) => tables.find((table) => table.cells.some((cell) => cell.evidence_key === key));
  const setRoving = (key) => { const table = tableOf(key); if (table) setRovingMap((map) => (map[table.key] === key ? map : { ...map, [table.key]: key })); };
  const tabKeyOf = (table) => (table.cells.some((cell) => cell.evidence_key === roving[table.key]) ? roving[table.key] : table.rows[0]?.[0]?.evidence_key);
  const announce = (keys) => {
    const summary = summarizeSelection(all.filter((cell) => keys.includes(cell.evidence_key)));
    if (summary) onAnnounce(`Đã chọn ${summary.count} ô, tổng ${formatValue(String(Math.round(summary.sum * 100) / 100))}.${summary.caveats.length ? ` Lưu ý: ${summary.caveats.join(", ")}.` : ""}`);
  };
  const select = (keys) => { onSelect(keys); announce(keys); };
  const focusCell = (key) => { setRoving(key); window.requestAnimationFrame(() => document.querySelector(`[data-cell="${CSS.escape(key)}"]`)?.focus()); };

  const onPointerDown = (event) => {
    lastPointer.current = event.pointerType || "mouse";
    // Choosing a cell for a calculation is a tap, never a drag.
    if (picking || event.button !== 0 || (event.pointerType === "touch" && !selectMode)) return;
    const rect = event.currentTarget.getBoundingClientRect();
    drag.current = { x0: event.clientX - rect.left, y0: event.clientY - rect.top, rect, moved: false, id: event.pointerId, start: event.target.closest?.("[data-cell]")?.dataset.cell ?? null, stage: event.currentTarget.closest(".rd-stage") };
  };
  useEffect(() => {
    const move = (event) => {
      const state = drag.current;
      if (!state || event.pointerId !== state.id) return;
      const x = event.clientX - state.rect.left; const y = event.clientY - state.rect.top;
      if (!state.moved && Math.hypot(x - state.x0, y - state.y0) < 6) return;
      if (!state.moved) state.stage?.classList.add("dragging");
      state.moved = true;
      const area = { left: Math.min(x, state.x0), top: Math.min(y, state.y0), width: Math.abs(x - state.x0), height: Math.abs(y - state.y0) };
      setBand(area);
      // As in a spreadsheet: the start cell and the cell under the pointer span the selection.
      // The cell under the pointer, looking through the bar over the top of the page.
      const here = document.elementsFromPoint(event.clientX, event.clientY).find((node) => node.matches?.(".rd-cells [data-cell]"))?.dataset.cell;
      let keys;
      if (state.start) {
        if (!here || tableOf(here) !== tableOf(state.start)) return;
        keys = cellRange(tableOf(here), state.start, here);
      } else {
        // A drag that starts on blank page takes the cells whose middle is inside the box.
        keys = all.filter((cell) => { const b = box(cell); const cx = b.left + b.width / 2; const cy = b.top + b.height / 2; return cx >= area.left && cx <= area.left + area.width && cy >= area.top && cy <= area.top + area.height; }).map((cell) => cell.evidence_key);
      }
      // Kept on the drag itself: a fast release can come before React has rendered the last move.
      state.keys = keys;
      onSelect(keys);
    };
    const up = (event) => {
      const state = drag.current;
      if (!state || event.pointerId !== state.id) return;
      drag.current = null;
      state.stage?.classList.remove("dragging");
      // The click that ends a drag must not open a card; clear the flag once that click has passed.
      if (state.moved) { suppress.current = true; window.setTimeout(() => { suppress.current = false; }, 0); setBand(null); announce(state.keys ?? []); }
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
    // The browser took the touch over (a scroll or a system gesture): keep what was selected so far.
    window.addEventListener("pointercancel", up);
    return () => { window.removeEventListener("pointermove", move); window.removeEventListener("pointerup", up); window.removeEventListener("pointercancel", up); };
  });

  const onCellClick = (event, key) => {
    if (suppress.current) { suppress.current = false; return; }
    // A finger cannot pick one of rows this close: the first tap zooms in, the next one acts on the cell.
    // Once the page is as large as it gets, the tap acts on the cell.
    if (lastPointer.current === "touch" && (pitch.current.get(key) ?? Infinity) < 24 && onDenseTap?.(key, pitch.current.get(key))) return;
    if (picking) {
      // On touch the first tap shows the new result, a second tap on the same cell uses it.
      if (lastPointer.current === "touch" && pickHover !== key) onPickHover(key);
      else onPickChoose(key);
      return;
    }
    setRoving(key);
    if (event.shiftKey && anchor.current && tableOf(anchor.current) === tableOf(key)) { select(cellRange(tableOf(key), anchor.current, key)); return; }
    anchor.current = key;
    onOpen(key);
  };
  const onKeyDown = (event, key) => {
    const move = ARROWS[event.key];
    if (event.key === "Enter" || event.key === " ") { event.preventDefault(); onCellClick(event, key); return; }
    if (!move) return;
    event.preventDefault();
    const next = neighbourCell(tableOf(key), key, move[0], move[1]);
    if (!next) return;
    if (event.shiftKey) { if (!anchor.current) anchor.current = key; select(cellRange(tableOf(key), anchor.current, next.evidence_key)); }
    else anchor.current = next.evidence_key;
    focusCell(next.evidence_key);
  };

  return <div className={`rd-cells${selectMode ? " select-mode" : ""}${picking ? " picking" : ""}`} onPointerDown={onPointerDown} onClick={(event) => { if (event.target === event.currentTarget && !suppress.current && !picking) onBlank?.(); suppress.current = false; }}>
    <p id="rd-grid-help" className="rd-sr">Mũi tên để đi giữa các ô, Shift và mũi tên để chọn nhiều ô, Enter để xem ô.</p>
    {tables.map((table, index) => <div key={table.key} role="grid" aria-multiselectable="true" aria-label={`Bảng ${index + 1}, trang ${page}`} aria-describedby="rd-grid-help">
      {table.rows.map((row, rowIndex) => <div key={rowIndex} role="row" className="rd-cellrow">
        {row.map((cell) => {
          const value = cellNumber(cell);
          return <div key={cell.evidence_key} role="gridcell" data-cell={cell.evidence_key} tabIndex={cell.evidence_key === tabKeyOf(table) ? 0 : -1}
            aria-selected={selection.includes(cell.evidence_key)} aria-expanded={openKey === cell.evidence_key ? true : undefined}
            aria-label={`${cellName(cell)}: ${value == null ? (cell.raw_text ? `chưa rõ, PDF ghi ${cell.raw_text}` : "không có số") : valueWithUnit(cell)}${cellUnsure(cell) ? ", có thể đọc sai" : ""}${differsFromReading(cell.current_numeric_value, cell.original_numeric_value) ? ", đã sửa" : ""}`}
            className={`rd-hit${openKey === cell.evidence_key ? " open" : ""}`} style={box(cell)}
            onClick={(event) => onCellClick(event, cell.evidence_key)} onKeyDown={(event) => onKeyDown(event, cell.evidence_key)} onFocus={(event) => {
              setRoving(cell.evidence_key);
              // Keyboard focus previews; a tap also focuses, and its own first-tap preview must decide.
              if (picking && event.currentTarget.matches(":focus-visible")) onPickHover(cell.evidence_key, true);
            }}
            onPointerEnter={(event) => { if (picking && event.pointerType !== "touch") onPickHover(cell.evidence_key); }} />;
        })}
      </div>)}
    </div>)}
    {band && <div className="rd-band" style={band} aria-hidden="true" />}
  </div>;
}

/**
 * The numbers in the page's running text as buttons over their digits: one Tab
 * stop, arrow keys go to the next or previous number in reading order, Enter
 * or a tap opens the number's card. Text numbers are not selected or summed.
 */
function ProseLayer({ cells, size, page, openKey, picking, pickHover, onPickHover, onPickChoose, onOpen, label = "Số trong đoạn văn", helpId = "rd-prose-help" }) {
  const lastPointer = useRef("mouse");
  const [roving, setRoving] = useState(null);
  const tabKey = cells.some((cell) => cell.evidence_key === roving) ? roving : cells[0]?.evidence_key;
  // On touch a number is at least 24 px tall (WCAG 2.5.8), but never reaches a number on the line above or below.
  const touch = typeof window !== "undefined" && Boolean(window.matchMedia?.("(pointer: coarse)").matches);
  const room = useMemo(() => {
    const out = new Map();
    if (!touch) return out;
    const boxes = cells.map((cell) => clampBox(cell.bbox));
    boxes.forEach(([x0, y0, x1, y1], i) => {
      const middle = (y0 + y1) / 2 * size.height;
      const gaps = boxes.filter(([a0, , a1], j) => j !== i && a0 * size.width < x1 * size.width + 24 && a1 * size.width > x0 * size.width - 24)
        .map(([, b0, , b1]) => Math.abs((b0 + b1) / 2 * size.height - middle)).filter((gap) => gap > 1);
      out.set(cells[i].evidence_key, Math.min(24, ...gaps.map((gap) => gap - 2)));
    });
    return out;
  }, [cells, size, touch]);
  const box = (cell) => {
    const [x0, y0, x1, y1] = clampBox(cell.bbox);
    const height = Math.max((y1 - y0) * size.height + 6, room.get(cell.evidence_key) ?? 0);
    const width = Math.max((x1 - x0) * size.width + 8, touch ? 24 : 0);
    return { left: (x0 + x1) / 2 * size.width - width / 2, top: (y0 + y1) / 2 * size.height - height / 2, width, height };
  };
  const focusCell = (key) => { setRoving(key); window.requestAnimationFrame(() => document.querySelector(`[data-cell="${CSS.escape(key)}"]`)?.focus()); };
  const act = (key) => {
    setRoving(key);
    if (!picking) { onOpen(key); return; }
    // As in a table: on touch the first tap shows the new result, a second tap uses it.
    if (lastPointer.current === "touch" && pickHover !== key) onPickHover(key);
    else onPickChoose(key);
  };
  const onKeyDown = (event, index) => {
    const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[event.key];
    if (event.key === "Enter" || event.key === " ") { event.preventDefault(); act(cells[index].evidence_key); return; }
    const next = event.key === "Home" ? 0 : event.key === "End" ? cells.length - 1 : step ? index + step : null;
    if (next == null) return;
    event.preventDefault();
    if (cells[next]) focusCell(cells[next].evidence_key);
  };
  return <div className={`rd-prose${picking ? " picking" : ""}`} role="group" aria-label={`${label}, trang ${page}`} aria-describedby={helpId}>
    <p id={helpId} className="rd-sr">Mũi tên để đi giữa các số, Enter để xem hoặc sửa số.</p>
    {cells.map((cell, index) => <button key={cell.evidence_key} type="button" data-cell={cell.evidence_key} tabIndex={cell.evidence_key === tabKey ? 0 : -1}
      aria-expanded={openKey === cell.evidence_key ? true : undefined}
      aria-label={`${cellName(cell)}: ${cell.current_numeric_value == null ? cell.raw_text : valueWithUnit(cell)}${cellUnsure(cell) ? ", có thể đọc sai" : ""}${differsFromReading(cell.current_numeric_value, cell.original_numeric_value) ? ", đã sửa" : ""}`}
      className={`rd-hit${openKey === cell.evidence_key ? " open" : ""}`} style={box(cell)}
      onPointerDown={(event) => { lastPointer.current = event.pointerType || "mouse"; }}
      onClick={() => act(cell.evidence_key)} onKeyDown={(event) => onKeyDown(event, index)}
      onFocus={(event) => { setRoving(cell.evidence_key); if (picking && event.currentTarget.matches(":focus-visible")) onPickHover(cell.evidence_key, true); }}
      onPointerEnter={(event) => { if (picking && event.pointerType !== "touch") onPickHover(cell.evidence_key); }} />)}
  </div>;
}

/** A retry replaces only this document task; the chat and scoped position memory stay mounted. */
export function PdfStage(props) {
  const scope = props.memory?.scope ?? JSON.stringify([props.report?.sessionId, props.report?.id, props.report?.version_id, props.report?.sha256]);
  const [reload, setReload] = useState({ scope: null, count: 0 });
  const attempt = reload.scope === scope ? reload.count : 0;
  // Legacy callers still preserve position during a retry, without a shared anonymous cache.
  const temporary = useMemo(() => {
    let value = {};
    return { read: () => structuredClone(value), patch: (patch) => { value = structuredClone({ ...value, ...patch }); } };
  }, [scope]);
  return <PdfStageContent key={`${scope}:${attempt}`} {...props} memory={props.memory ?? temporary}
    forceLoad={attempt > 0} onRetry={() => setReload({ scope, count: attempt + 1 })} />;
}

function PdfStageContent({ report, memory, forceLoad = false, onRetry, focus, onClearFocus, processing, markedPages, evidences = [], openKey = null, onOpenCell, onCloseCard, selection = [], onSelect, renderCard, checks = [], onDismissCheck, onAskSelection, askingSelection = false, onChartSelection = null, peekKey = null, onPeek, pick = null, onPickHover, onPickChoose, onPickCancel }) {
  const scrollRef = useRef(null);
  const canvasRef = useRef(null);
  const renderRef = useRef(null);
  const activePdfRef = useRef(null);
  const fitRequest = useRef(0);
  const savedView = useMemo(() => {
    const value = memory?.read().pdf;
    return value && Number.isInteger(value.page) && value.page > 0 && Number.isFinite(value.scale)
      ? { ...value, scale: Math.max(MIN_SCALE, Math.min(MAX_SCALE, value.scale)) } : null;
  }, [memory]);
  const autoFit = useRef(savedView?.autoFit !== false);
  const [pdf, setPdf] = useState(null);
  const [renderedPage, setRenderedPage] = useState(null);
  const [page, setPage] = useState(savedView?.page ?? 1);
  const [scale, setScale] = useState(savedView?.autoFit === false ? savedView.scale : null);
  const [size, setSize] = useState(null);
  const [items, setItems] = useState([]);
  const [error, setError] = useState("");
  const [live, setLive] = useState("");
  // Clear first, so the same sentence twice is still read out.
  const announce = useCallback((text) => { setLive(""); window.requestAnimationFrame(() => setLive(text)); }, []);
  // On touch, a drag scrolls the page; this switch makes a drag select cells instead.
  const [selectMode, setSelectMode] = useState(false);
  const [narrow, setNarrow] = useState(false);
  // "Số đã đọc": shade every number the app read, so a number left unshaded is one it missed.
  const [showRead, setShowRead] = useState(() => { try { return localStorage.getItem(SHOW_READ_KEY) === "yes"; } catch { return false; } });
  // A short note over the page after a dense tap zoomed in, so the zoom is seen and not only heard.
  const [hint, setHint] = useState(null);
  const viewPosition = useViewerPosition({ memory, kind: "pdf", initial: savedView, scrollRef,
    ready: Boolean(pdf && renderedPage === page && size?.page === page && size?.scale === scale), priority: Boolean(focus?.page),
    capture: (node) => ({ page, scale, autoFit: autoFit.current, ...scrollPosition(node) }),
    restore: (node, value) => { restoreScrollPosition(node, value); },
  });
  const retry = () => {
    viewPosition.remember();
    if (pdf && scale) {
      const node = scrollRef.current;
      memory.patch({ pdf: { page, scale, autoFit: autoFit.current,
        ...(node && renderedPage === page ? scrollPosition(node) : { x: 0, y: 0 }) } });
    }
    onRetry();
  };
  useLayoutEffect(() => {
    if (forceLoad) scrollRef.current?.closest(".rd-stage")?.focus({ preventScroll: true });
  }, [forceLoad]);
  useEffect(() => {
    if (!hint) return undefined;
    const timer = window.setTimeout(() => setHint(null), 2600);
    return () => window.clearTimeout(timer);
  }, [hint]);
  const toggleRead = () => {
    const next = !showRead;
    try { localStorage.setItem(SHOW_READ_KEY, next ? "yes" : "no"); } catch { /* private mode */ }
    setShowRead(next);
    // The meaning of the shading is said out loud too: a tooltip never reaches touch or keyboard users.
    if (next) announce(`Đang hiện ${evidences.filter((cell) => cell.page_number === page && cell.current_numeric_value != null && clampBox(cell.bbox)).length} số đã đọc`);
  };
  useEffect(() => {
    const node = scrollRef.current;
    if (!node || typeof ResizeObserver === "undefined") return undefined;
    const observer = new ResizeObserver(() => setNarrow(node.clientWidth < 640));
    observer.observe(node);
    return () => observer.disconnect();
  }, []);

  // Load the PDF itself; it shows even while the text is still being read.
  useEffect(() => {
    let disposed = false;
    let task;
    const controller = new AbortController();
    activePdfRef.current = null;
    setPdf(null); setRenderedPage(null); setPage(savedView?.page ?? 1); setError(""); setItems([]); setSize(null);
    setScale(savedView?.autoFit === false ? savedView.scale : null); autoFit.current = savedView?.autoFit !== false;
    scrollRef.current?.scrollTo({ top: 0, left: 0 });
    if (!report) return undefined;
    Promise.all([import("pdfjs-dist"), loadDocumentBytes(report, { signal: controller.signal, force: forceLoad })]).then(([pdfjs, data]) => {
      if (disposed) return null;
      pdfjs.GlobalWorkerOptions.workerSrc = workerUrl;
      task = pdfjs.getDocument({ data });
      return task.promise;
    }).then((loaded) => {
      if (loaded && !disposed) {
        activePdfRef.current = loaded;
        setPage((current) => Math.min(Math.max(1, current), loaded.numPages));
        setPdf(loaded);
      }
    })
      .catch((reason) => { if (!disposed) setError(reason?.message || "Không mở được PDF"); });
    return () => {
      disposed = true;
      controller.abort();
      activePdfRef.current = null;
      const rendering = renderRef.current;
      rendering?.cancel();
      Promise.resolve(rendering?.promise).catch(() => {}).then(() => task?.destroy()).catch(() => {});
    };
  }, [report?.id, report?.version_id, report?.sha256, report?.file_url]);

  const fit = useCallback(async () => {
    const currentPdf = pdf;
    if (!currentPdf || !scrollRef.current || activePdfRef.current !== currentPdf) return;
    const requestId = ++fitRequest.current;
    try {
      const first = await currentPdf.getPage(page);
      const node = scrollRef.current;
      if (activePdfRef.current !== currentPdf || !autoFit.current || requestId !== fitRequest.current || !node) return;
      const base = first.getViewport({ scale: 1 });
      if (!node.clientWidth) return;
      const next = Math.max(MIN_SCALE, Math.min(1.6, (node.clientWidth - 48) / base.width));
      setScale((current) => Math.abs(current - next) < 0.01 ? current : next);
    } catch (reason) {
      // ResizeObserver may finish a page request as its PDF task is destroyed on document switch.
      if (activePdfRef.current !== currentPdf || !autoFit.current || requestId !== fitRequest.current) return;
      setError(reason?.message || "Không thể điều chỉnh kích thước PDF");
    }
  }, [pdf, page]);

  useEffect(() => {
    const node = scrollRef.current;
    if (!pdf || !node) return undefined;
    const refit = () => { if (autoFit.current) fit(); };
    refit();
    if (typeof ResizeObserver === "undefined") return undefined;
    const observer = new ResizeObserver(refit);
    observer.observe(node);
    return () => observer.disconnect();
  }, [pdf, fit]);

  useEffect(() => {
    // Draw only once the page has its fitted size, so the zoom never jumps after loading.
    if (!pdf || !canvasRef.current || !scale) return undefined;
    let cancelled = false;
    setError("");
    pdf.getPage(page).then((pdfPage) => {
      if (cancelled) return;
      const viewport = pdfPage.getViewport({ scale });
      const ratio = window.devicePixelRatio || 1;
      const canvas = canvasRef.current;
      delete canvas.dataset.renderedPage;
      canvas.width = Math.floor(viewport.width * ratio);
      canvas.height = Math.floor(viewport.height * ratio);
      canvas.style.width = `${viewport.width}px`;
      canvas.style.height = `${viewport.height}px`;
      setSize({ width: viewport.width, height: viewport.height, transform: viewport.transform, scale, page });
      pdfPage.getTextContent().then((content) => { if (!cancelled) setItems(content.items.filter((item) => item.str?.trim())); }).catch(() => { if (!cancelled) setItems([]); });
      renderRef.current?.cancel();
      renderRef.current = pdfPage.render({ canvasContext: canvas.getContext("2d"), viewport, transform: ratio === 1 ? null : [ratio, 0, 0, ratio, 0, 0] });
      renderRef.current.promise.then(() => {
        if (!cancelled) { canvas.dataset.renderedPage = String(page); setRenderedPage(page); }
      }).catch((reason) => {
        if (!cancelled && reason?.name !== "RenderingCancelledException") setError(reason?.message || "Không vẽ được trang");
      });
    }).catch((reason) => { if (!cancelled) setError(reason?.message || "Không vẽ được trang"); });
    return () => { cancelled = true; renderRef.current?.cancel(); };
  }, [pdf, page, scale]);

  // Go to the page of whatever was tapped, and zoom in when its digits would
  // be smaller than about 14 px, so the number in the ring can be read.
  useEffect(() => {
    if (!pdf || !focus?.page) return;
    setPage(Math.min(Math.max(1, focus.page), pdf.numPages));
    const box = (focus.boxes ?? []).map(clampBox).find(Boolean);
    if (!box || !size) return;
    const pageHeight = size.height / size.scale;
    const textPx = (box[3] - box[1]) * pageHeight * size.scale;
    // Digit boxes are tighter than the font, so 9 px of box is already readable text. A box under
    // 3 px is a dash or a rule, with nothing to read. One tap zooms at most 1.6x so the row name stays in view.
    const phone = window.matchMedia?.("(max-width: 700px)").matches;
    if (textPx < 3 || (textPx >= 9 && !phone)) return;
    if (phone && textPx >= 11) return;
    // Never so far that the row name leaves the view: the zoom stops where the row from its name to the cell still fits.
    const node = scrollRef.current;
    const band = focus.key && focus.page === page ? cellBands(evidences, focus.key, page, textRunBoxes(items, size)) : null;
    const rowLeft = Math.min(box[0], band?.row[0] ?? box[0]);
    const rowFits = node ? (node.clientWidth - (phone ? 24 : 48) - 32) / Math.max(0.02, (box[2] - rowLeft) * (size.width / size.scale)) : Infinity;
    const next = Math.min(2.2, rowFits, Math.max(size.scale * Math.min(1.6, 13 / textPx), phone ? 1.4 : 0));
    if (next <= size.scale * 1.05) return;
    autoFit.current = false;
    setScale(next);
  }, [focus?.nonce, pdf]);

  // Keep the middle of the view in place when zooming with the buttons.
  const anchor = useRef(null);
  useEffect(() => {
    const node = scrollRef.current;
    if (!node || !anchor.current || !size) return;
    // vx, vy: where that point sits in the view (the middle for buttons, the fingers for a pinch).
    const { cx, cy, vx = node.clientWidth / 2, vy = node.clientHeight / 2 } = anchor.current;
    anchor.current = null;
    node.scrollTo({ left: Math.max(0, cx * node.scrollWidth - vx), top: Math.max(0, cy * node.scrollHeight - vy) });
  }, [size?.width]);
  // Trackpad pinch (a wheel event with ctrlKey in Chrome, Edge and Firefox; gesture events in Safari)
  // and Ctrl+wheel zoom the page, at most once per frame, around the point under the fingers.
  useEffect(() => {
    const node = scrollRef.current;
    if (!node) return undefined;
    let factor = 1;
    let frame = 0;
    let point = null;
    let gestureScale = 1;
    const queue = (multiplier, clientX, clientY) => {
      factor *= multiplier;
      const rect = node.getBoundingClientRect();
      point = { vx: clientX - rect.left, vy: clientY - rect.top };
      if (frame) return;
      frame = window.requestAnimationFrame(() => {
        frame = 0;
        const step = factor;
        factor = 1;
        if (node.scrollWidth) anchor.current = { cx: (node.scrollLeft + point.vx) / node.scrollWidth, cy: (node.scrollTop + point.vy) / node.scrollHeight, vx: point.vx, vy: point.vy };
        autoFit.current = false;
        setScale((value) => Math.max(MIN_SCALE, Math.min(MAX_SCALE, (value ?? 1) * step)));
      });
    };
    const onWheel = (event) => {
      if (!event.ctrlKey) return;
      event.preventDefault();
      // A mouse wheel notch sends 100 or 120 (or one line): it becomes ~25%, not 2.7x. A trackpad pinch
      // sends small deltas that the browser may merge into one larger event, so those are used as they are.
      const notch = event.deltaMode !== 0 || (Math.abs(event.deltaY) >= 100 && Number.isInteger(event.deltaY));
      const delta = notch ? Math.sign(event.deltaY) * 25 : Math.max(-80, Math.min(80, event.deltaY));
      queue(Math.exp(-delta * 0.01), event.clientX, event.clientY);
    };
    const onGestureStart = (event) => { event.preventDefault(); gestureScale = 1; };
    const onGestureChange = (event) => {
      event.preventDefault();
      queue(event.scale / gestureScale, event.clientX, event.clientY);
      gestureScale = event.scale;
    };
    node.addEventListener("wheel", onWheel, { passive: false });
    node.addEventListener("gesturestart", onGestureStart);
    node.addEventListener("gesturechange", onGestureChange);
    return () => {
      node.removeEventListener("wheel", onWheel);
      node.removeEventListener("gesturestart", onGestureStart);
      node.removeEventListener("gesturechange", onGestureChange);
      window.cancelAnimationFrame(frame);
    };
  }, [pdf]);
  // After a zoom the open card may sit past the edge of the view; bring it back in.
  useEffect(() => {
    if (!openKey || narrow) return undefined;
    const frame = window.requestAnimationFrame(() => scrollRef.current?.querySelector(".rd-cellcard-anchor")?.scrollIntoView({ block: "nearest", inline: "nearest" }));
    return () => window.cancelAnimationFrame(frame);
  }, [size?.width]);
  const goToPage = (next) => {
    setPage(next);
    scrollRef.current?.scrollTo({ top: 0 });
  };

  const onFocusPage = focus?.page === page;
  const boxes = onFocusPage && size ? ((focus.boxes ?? []).map(clampBox).filter(Boolean).length ? (focus.boxes ?? []).map(clampBox).filter(Boolean) : quoteBoxes(items, size, focus.quote)) : [];
  const toRect = ([x0, y0, x1, y1], pad = PAD) => ({ x: x0 * size.width - pad, y: y0 * size.height - pad, w: (x1 - x0) * size.width + pad * 2, h: (y1 - y0) * size.height + pad * 2 });
  const rects = size ? boxes.map((box) => toRect(box)) : [];
  // Row and column through a single table cell; a calculation colours its inputs instead.
  const multi = rects.length > 1 && focus?.parts?.length === rects.length;
  const bands = size && rects.length === 1 && focus?.key ? cellBands(evidences, focus.key, page, textRunBoxes(items, size)) : null;

  const tables = useMemo(() => (size ? pageTables(evidences, page) : []), [evidences, page, size]);
  const prose = useMemo(() => (size ? pageProse(evidences, page) : []), [evidences, page, size]);
  const chartLabels = useMemo(() => (size ? pageChartLabels(evidences, page) : []), [evidences, page, size]);
  const byKey = useMemo(() => new Map(evidences.map((cell) => [cell.evidence_key, cell])), [evidences]);
  const picked = selection.map((key) => byKey.get(key)).filter(Boolean);
  const summary = summarizeSelection(picked, evidences.filter((cell) => cell.page_number === page));
  const openCell = openKey ? byKey.get(openKey) : null;
  const cardHere = Boolean(openCell && size && openCell.page_number === page && clampBox(openCell.bbox));
  const pxBox = (cell, pad = 0) => toRect(clampBox(cell.bbox), pad);
  // The card hangs below the whole row, never over the row name or the column header.
  const cardPlace = (() => {
    if (!cardHere || narrow) return null;
    // A number in running text has no row: the card hangs below its own line.
    const row = openCell.table_locator
      ? tables.flatMap((table) => table.cells).filter((cell) => cell.table_locator?.table_region_key === openCell.table_locator.table_region_key && cell.table_locator?.row_index === openCell.table_locator.row_index)
      : [openCell];
    const bottom = Math.max(...row.map((cell) => pxBox(cell).y + pxBox(cell).h));
    const own = pxBox(openCell);
    const left = Math.max(8, Math.min(own.x + own.w / 2 - 40, size.width - 340));
    return { left, top: bottom + 10, notch: Math.max(12, Math.min(own.x + own.w / 2 - left - 6, 300)) };
  })();
  const pageUnsure = size ? evidences.filter((cell) => cell.page_number === page && clampBox(cell.bbox) && cell.table_locator && isNumberCell(cell) && cellUnsure(cell)) : [];
  const pageRead = size && showRead ? evidences.filter((cell) => cell.page_number === page && cell.current_numeric_value != null && clampBox(cell.bbox)) : [];
  const pageEdited = size ? evidences.filter((cell) => cell.page_number === page && clampBox(cell.bbox) && differsFromReading(cell.current_numeric_value, cell.original_numeric_value)) : [];
  // What a badge must not cover: the other numbers and the printed words of the page.
  const obstacles = useMemo(() => (size ? [...evidences.filter((cell) => cell.page_number === page && clampBox(cell.bbox)).map((cell) => toRect(clampBox(cell.bbox), 0)), ...textRunBoxes(items, size).map((box) => toRect(box, 0))] : []), [evidences, page, size, items]);
  const formulaShown = Boolean(focus?.formula && readableFormula(focus.formula.expression, focus.result));
  const pickCells = pick ? (pick.candidates ?? []).map((key) => byKey.get(key)).filter((cell) => cell && cell.page_number === page && clampBox(cell.bbox)) : [];
  // One outlined cell: the one a pick would use, else the input under the pointer or keyboard focus.
  const outline = [pick?.preview?.key, peekKey].map((key) => key && byKey.get(key)).find((cell) => cell && cell.page_number === page && clampBox(cell.bbox)) ?? null;
  // The problem of the focused check, or of the total cell whose card is open: "Bỏ qua" stays in reach either way.
  const focusProblem = focus?.key ? checks.find((check) => !check.ok && (check.chip.key === focus.key || check.keys?.[0] === focus.key)) : null;
  const pageProblems = size ? checks.filter((check) => !check.ok).map((check) => byKey.get(check.keys?.[0])).filter((cell) => cell && cell.page_number === page && clampBox(cell.bbox)) : [];
  const closeCard = useCallback(() => { const key = openKey; onCloseCard?.({ byUser: true }); if (key) window.requestAnimationFrame(() => document.querySelector(`[data-cell="${CSS.escape(key)}"]`)?.focus({ preventScroll: true })); }, [openKey, onCloseCard]);

  // Bring the first ring into view.
  useEffect(() => {
    const node = scrollRef.current;
    if (!node || !rects.length) return;
    // Move only as far as needed, so row and column names next to the cell stay in view.
    const margin = 48;
    const x0 = Math.min(...rects.map((r) => r.x)) + 24;
    const x1 = Math.max(...rects.map((r) => r.x + r.w)) + 24;
    const y0 = Math.min(...rects.map((r) => r.y)) + 24;
    const y1 = Math.max(...rects.map((r) => r.y + r.h)) + 24;
    // The row name, left of a table cell: kept in view too whenever the row fits the width.
    const rowLeft = bands ? toRect(bands.row, 0).x + 24 : x0;
    const from = x1 - rowLeft + margin * 2 <= node.clientWidth ? rowLeft : x0;
    let left = node.scrollLeft;
    if (x1 > left + node.clientWidth - margin) left = x1 - node.clientWidth + margin;
    if (from < left + margin) left = from - margin;
    // The bar floats over the top of the page: a cell under it is moved just below it, not a third of the screen.
    const inset = Math.max(margin, (node.parentElement?.querySelector(".rd-focusbar")?.offsetHeight ?? 0) + 16);
    let top = node.scrollTop;
    if (y0 < top + inset) top = y0 - inset;
    else if (y1 > top + node.clientHeight - margin) top = Math.min(y1 - node.clientHeight + margin, y0 - inset);
    top = Math.max(0, top); left = Math.max(0, left);
    // No call when nothing moves: a no-op smooth scroll would cancel the card's own scroll into view.
    if (Math.abs(top - node.scrollTop) > 1 || Math.abs(left - node.scrollLeft) > 1) node.scrollTo({ top, left, behavior: scrollBehavior() });
  }, [focus?.nonce, size?.width, rects.length]);

  // Screen readers hear the choice once when it starts, and a preview only when the keyboard asked for it:
  // reading every mouse-over aloud would bury everything else.
  const pickByKeys = useRef(false);
  useEffect(() => {
    if (pick?.key) announce(`Chọn ô thay cho số ${pick.index + 1}, ${pick.value}. Mũi tên để xem kết quả mới, Enter để dùng ô, Esc để hủy.`);
  }, [pick?.key]);
  useEffect(() => {
    const text = pick?.preview?.text;
    if (pickByKeys.current && text && !text.includes("…")) announce(`${pick.preview.warning ? "Có thể không có nghĩa. " : ""}${text}`);
  }, [pick?.preview?.text]);

  // Choosing starts at the cell being replaced, so arrow keys move from there at once.
  useEffect(() => {
    if (!pick?.key) return undefined;
    const frame = window.requestAnimationFrame(() => document.querySelector(`[data-cell="${CSS.escape(pick.key)}"]`)?.focus({ preventScroll: true }));
    return () => window.cancelAnimationFrame(frame);
  }, [pick?.key, page]);

  // A card or selection from another page is closed when the page changes.
  useEffect(() => {
    if (openCell && openCell.page_number !== page) onCloseCard?.();
    if (picked.some((cell) => cell.page_number !== page)) onSelect?.([]);
  }, [page]);

  // On a phone the sheet covers the lower page: lift the tapped cell above it.
  useEffect(() => {
    if (!cardHere || !narrow) return undefined;
    const node = scrollRef.current;
    const frame = window.requestAnimationFrame(() => {
      const stage = node?.closest(".rd-stage");
      const sheet = stage?.querySelector(".rd-cellsheet");
      const hit = node?.querySelector(`[data-cell="${CSS.escape(openKey)}"]`);
      if (!sheet || !hit) return;
      // Room below the page so even the last row can scroll above the sheet.
      node.style.paddingBottom = `${sheet.offsetHeight}px`;
      stage.scrollIntoView({ block: "nearest" });
      const over = hit.getBoundingClientRect().bottom + 12 - sheet.getBoundingClientRect().top;
      const under = node.getBoundingClientRect().top + 8 - hit.getBoundingClientRect().top;
      if (over > 0) node.scrollBy({ top: over });
      else if (under > 0) node.scrollBy({ top: -under });
    });
    return () => { window.cancelAnimationFrame(frame); if (node) node.style.paddingBottom = ""; };
  }, [openKey, cardHere, narrow]);

  const zoom = (step) => {
    const node = scrollRef.current;
    if (node && node.scrollWidth) anchor.current = { cx: (node.scrollLeft + node.clientWidth / 2) / node.scrollWidth, cy: (node.scrollTop + node.clientHeight / 2) / node.scrollHeight };
    autoFit.current = false;
    setScale((value) => Math.max(MIN_SCALE, Math.min(MAX_SCALE, (value ?? 1) + step)));
  };
  const fitPage = () => { autoFit.current = true; fit(); };
  /**
   * A tap among rows too close for a finger: zoom so rows are about 32 px apart. When the row,
   * from its name to the cell, can still fit the width with rows a finger can tell apart, the
   * zoom stops there and the row name stays in view; else the cell goes to the right edge, as
   * much of its row as fits shows on the left, and the note over the page names the row.
   * Returns false when the page cannot grow, so the tap acts on the cell instead.
   */
  const zoomToCell = (key, rowPitch) => {
    const cell = byKey.get(key);
    const box = clampBox(cell?.bbox);
    const node = scrollRef.current;
    if (!box || !scale || !size || !node) return false;
    const target = Math.min(MAX_SCALE, scale * 32 / Math.max(rowPitch, 4));
    const band = cellBands(evidences, key, page, textRunBoxes(items, size));
    const rowLeft = Math.min(box[0], band?.row[0] ?? box[0]);
    const rowFits = (node.clientWidth - 40) / Math.max(0.02, (box[2] - rowLeft) * (size.width / size.scale));
    const wholeRow = rowFits >= target || rowPitch * rowFits / scale >= 22;
    const next = wholeRow ? Math.min(target, rowFits) : target;
    if (next <= scale * 1.05) return false;
    anchor.current = wholeRow
      ? { cx: rowLeft, cy: (box[1] + box[3]) / 2, vx: 16, vy: node.clientHeight / 2 }
      : { cx: box[2], cy: (box[1] + box[3]) / 2, vx: node.clientWidth - 16, vy: node.clientHeight / 2 };
    autoFit.current = false;
    setScale(next);
    const name = cell.table_locator?.row_header?.trim();
    const text = `Đã phóng to${name ? ` · ${name}` : ""}. Chạm lại vào số để xem.`;
    setHint({ text, nonce: Date.now() });
    announce(text);
    return true;
  };
  const numPages = pdf?.numPages ?? report?.page_count ?? 0;

  useEffect(() => {
    const onKey = (event) => {
      const stage = scrollRef.current?.closest(".rd-stage");
      if (event.defaultPrevented || !stage?.contains(event.target) || stage.closest("[hidden], [inert]")) return;
      if (event.target.closest?.("input, textarea, [contenteditable]")) return;
      // A panel, dialog or menu on top handles its own keys first.
      if (document.querySelector(".rd-panel, .rd-modal-back, .rd-popover")) return;
      if (event.key === "Escape") {
        if (pick) onPickCancel?.();
        else if (cardHere) closeCard();
        else if (selection.length) onSelect?.([]);
        else onClearFocus?.();
        return;
      }
      // Inside a table the arrows move between cells, not pages.
      if (event.defaultPrevented || event.target.closest?.('[role="gridcell"], .rd-cellcard, .rd-chart')) return;
      if (event.key === "ArrowRight" && pdf && page < pdf.numPages) { event.preventDefault(); goToPage(page + 1); }
      if (event.key === "ArrowLeft" && page > 1) { event.preventDefault(); goToPage(page - 1); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [pdf, page, onClearFocus, cardHere, closeCard, selection.length, onSelect, pick, onPickCancel]);


  return <section className="rd-stage" aria-label="Trang báo cáo" tabIndex={0}>
    {pdf && pdf.numPages > 1 && <nav className="rd-rail" aria-label="Các trang">
      {Array.from({ length: pdf.numPages }, (_, index) => <Thumb key={index} pdf={pdf} number={index + 1} active={page === index + 1} marked={markedPages?.has(index + 1)} onOpen={goToPage} />)}
    </nav>}
    {pick && <div className={`rd-focusbar rd-pickbar${pick.preview?.warning ? " unsure" : ""}`}>
      {/* Two fixed lines: the bar never changes height while you move over cells, so the page does not move under the pointer. */}
      {/* A doubtful cell shows why on the first line, before the reader chooses it. */}
      <p>{pick.preview?.warning
        ? <span className="rd-pick-line rd-pick-warn" title={pick.preview.warning}><i className="rd-mark unsure" aria-hidden="true">?</i>{pick.preview.warning}</span>
        : <span className="rd-pick-line"><b>Chọn ô</b> thay cho <span className="rd-tok" style={{ "--part": partColor(pick.index) }}><InputTag index={pick.index} />{pick.value}</span></span>}
        <span className="rd-pick-line rd-pick-preview" title={pick.preview?.text}>{pick.preview?.text ?? ""}</span></p>
      {pick.touch && pick.preview?.key && !pick.preview.refused && <button type="button" className="rd-button primary" onClick={() => onPickChoose?.(pick.preview.key)}>Dùng ô này</button>}
      <button type="button" className="rd-button" onClick={onPickCancel}>Hủy</button>
    </div>}
    {!pick && summary && <div className={`rd-focusbar rd-selbar${summary.caveats.length ? " unsure" : ""}`}>
      <button type="button" className="rd-focus-close" onClick={() => onSelect?.([])} aria-label="Bỏ chọn">×</button>
      <p><b>{summary.count} ô</b>{summary.additive && <><small>Tổng</small><b>{formatValue(String(Math.round(summary.sum * 100) / 100))}</b></>}<small>Trung bình</small><b>{formatValue(String(Math.round(summary.average * 10) / 10))}</b>{summary.change != null && <><small>{summary.changeFrom && summary.changeTo ? `Thay đổi từ ${summary.changeFrom} sang ${summary.changeTo}` : "Thay đổi"}</small><b>{summary.change >= 0 ? "+" : ""}{formatValue(String(Math.round(summary.change * 100) / 100))}%</b></>}
        {summary.caveats.map((caveat) => <span key={caveat} className="rd-caveat"><i className="rd-mark unsure" aria-hidden="true">?</i>{caveat}</span>)}</p>
      {onAskSelection && <button type="button" className="rd-button" aria-expanded={askingSelection} aria-controls="rd-asksugs" onClick={onAskSelection}>Hỏi</button>}
      {onChartSelection && <button type="button" className="rd-button" onClick={onChartSelection}>Vẽ biểu đồ</button>}
    </div>}
    {!pick && !summary && !focus?.page && showRead && <div className="rd-focusbar rd-coverbar"><p><i className="rd-cover-swatch" aria-hidden="true" />{processing ? (report?.extraction_status === "queued" ? "Đang chờ đọc…" : "Đang đọc trang này…") : `${pageRead.length} số đã đọc trên trang này`}</p></div>}
    {/* On a phone the open card's sheet says all the bar says: the bar steps aside for the page. */}
    {!pick && !summary && focus?.page && !(cardHere && narrow) && <div key={focus.nonce} className={`rd-focusbar${focus.unsure ? " unsure" : ""}`}>
      <button type="button" className="rd-focus-close" onClick={onClearFocus} aria-label="Bỏ đánh dấu">×</button>
      {focus.formula && formulaShown
        ? <p className="rd-parts">{focus.value && <b>{focus.value}</b>}<FormulaLine formula={focus.formula} result={focus.result} onPeek={onPeek} /><small>trang {focus.page}</small></p>
        : focus.parts?.length > 1
        ? <p className="rd-parts">{focus.value && <b>{focus.value}</b>}<small>tính từ</small>{focus.parts.map((part, i) => <span key={i} className="rd-tok" style={{ "--part": partColor(part.index ?? i) }} {...peekProps(part.key, onPeek)}><InputTag index={part.index ?? i} />{part.value}{part.label && <em>{part.label}</em>}</span>)}<small>trang {focus.page}</small></p>
        : <p>{focus.value && <b>{focus.value}</b>}<span>{focus.label || "Vị trí trong báo cáo"}{showRaw(focus) && <> · PDF ghi <q>{focus.raw}</q></>}{focus.unsure ? " · có thể đọc sai" : ""}</span><small className="rd-focus-page">trang {focus.page}</small></p>}
      {onFocusPage && !rects.length && size && <small>Không rõ vị trí</small>}
      {!onFocusPage && <button type="button" className="rd-button" onClick={() => goToPage(focus.page)}>Về trang {focus.page}</button>}
      {focusProblem && onDismissCheck && <button type="button" className="rd-button" onClick={() => onDismissCheck(focusProblem)}>Bỏ qua</button>}
    </div>}
    {hint && <p key={hint.nonce} className="rd-zoomhint" aria-hidden="true">{hint.text}</p>}
    {error && <div className="rd-stage-error" role="alert">
      <span className="rd-viewer-error-mark" aria-hidden="true"><Icon name="warning" size={22} /></span>
      <strong>Chưa mở được tài liệu</strong>
      <p>Chọn Thử lại để tải lại PDF. Nếu lỗi tiếp diễn, hãy thử một bản PDF khác.</p>
      <button type="button" className="rd-button primary" onClick={retry}><Icon name="refresh" size={16} /> Thử lại</button>
    </div>}
    {!error && renderedPage !== page && <div className="rd-stage-loading" role="status"><span className="rd-spinner" aria-hidden="true" />Đang mở tài liệu…</div>}
    <div className="rd-scroll" ref={scrollRef} onScroll={viewPosition.onScroll} aria-busy={!error && renderedPage !== page}>
      {!pdf && !error && <div className="rd-page-skeleton" aria-hidden="true" />}
      <div className="rd-page" aria-hidden={Boolean(error || renderedPage !== page) || undefined} style={{ ...(size ? { width: size.width, height: size.height } : {}), visibility: error || renderedPage !== page ? "hidden" : undefined }}>
        <canvas ref={canvasRef} />
        {processing && pdf && <div className="rd-scan" aria-hidden="true"><span /><em><i className="rd-spinner small" />{report?.extraction_status === "queued" ? "Đang chờ đọc…" : "Đang đọc trang này…"}</em></div>}
        {rects.length > 0 && <svg className={`rd-spotlight${focus?.unsure ? " unsure" : ""}`} width={size.width} height={size.height} onClick={onClearFocus} role="presentation">
          {bands && <g className="rd-bands">{[bands.row, bands.column].map((band, i) => { const r = toRect(band, 2); return <rect key={i} x={r.x} y={r.y} width={r.w} height={r.h} rx="3" />; })}</g>}
          {rects.map((r, i) => <rect key={`${focus.nonce}-${i}`} className="rd-cell" x={r.x} y={r.y} width={r.w} height={r.h} rx="3" style={multi ? { "--part": partColor(focus.parts[i].index ?? i) } : undefined} data-part={multi ? i : undefined} />)}
          {/* Numbered tags left of each input, the same numbers as in the card and the bar. */}
          {multi && rects.map((r, i) => <g key={`t-${focus.nonce}-${i}`} className="rd-page-tag" style={{ "--part": partColor(focus.parts[i].index ?? i), "--part-ink": partInk(focus.parts[i].index ?? i) }}><circle cx={r.x - 12} cy={r.y + r.h / 2} r="8" /><text x={r.x - 12} y={r.y + r.h / 2 + 3.5}>{(focus.parts[i].index ?? i) + 1}</text></g>)}
        </svg>}
        {size && <svg className="rd-marks" width={size.width} height={size.height} aria-hidden="true">
          {pageRead.map((cell) => { const r = pxBox(cell, 1); return <rect key={`r-${cell.evidence_key}`} className="rd-mark-read" x={r.x} y={r.y} width={r.w} height={r.h} rx="2" />; })}
          {picked.filter((cell) => cell.page_number === page && clampBox(cell.bbox)).map((cell) => { const r = pxBox(cell, 1); return <rect key={`s-${cell.evidence_key}`} className="rd-mark-selected" x={r.x} y={r.y} width={r.w} height={r.h} rx="2" />; })}
          {/* Badges sit left of the number, never over its digits. */}
          {/* A changed number keeps a mark under it, so an edit is never mistaken for what the PDF says. */}
          {pageEdited.map((cell) => { const r = pxBox(cell, 1); return <g key={`e-${cell.evidence_key}`} className="rd-mark-edited"><rect x={r.x} y={r.y} width={r.w} height={r.h} rx="2" /><line x1={r.x} x2={r.x + r.w} y1={r.y + r.h + 1} y2={r.y + r.h + 1} /></g>; })}
          {pageProblems.map((cell) => { const r = pxBox(cell, 2); const [cx, cy] = badgeSpot(r, obstacles); return <g key={`p-${cell.evidence_key}`} className="rd-mark-problem"><rect x={r.x} y={r.y} width={r.w} height={r.h} rx="2" /><circle cx={cx} cy={cy} r={BADGE} /><text x={cx} y={cy + 3.5}>!</text></g>; })}
          {pick && pickCells.map((cell) => { const r = pxBox(cell, 2); return <rect key={`c-${cell.evidence_key}`} className="rd-mark-cand" x={r.x} y={r.y} width={r.w} height={r.h} rx="2" />; })}
          {outline && (() => { const r = pxBox(outline, 3); return <rect className="rd-mark-peek" x={r.x} y={r.y} width={r.w} height={r.h} rx="3" />; })()}
          {pageUnsure.map((cell) => { const r = pxBox(cell, 0); const [cx, cy] = badgeSpot(r, obstacles); return <g key={`u-${cell.evidence_key}`} className="rd-mark-unsure"><rect x={r.x} y={r.y} width={r.w} height={r.h} rx="2" /><circle cx={cx} cy={cy} r={BADGE} /><text x={cx} y={cy + 3.5}>?</text></g>; })}
        </svg>}
        {size && tables.length > 0 && <CellLayer tables={tables} size={size} page={page} openKey={openKey} selection={selection} selectMode={selectMode}
          picking={Boolean(pick)} pickHover={pick?.preview?.key ?? null} onPickHover={(key, byKeyboard) => { pickByKeys.current = Boolean(byKeyboard); onPickHover?.(key); }} onPickChoose={(key) => onPickChoose?.(key)} onOpen={(key) => onOpenCell?.(key)} onSelect={(keys) => onSelect?.(keys)} onAnnounce={announce} onBlank={() => { onSelect?.([]); onCloseCard?.(); onClearFocus?.(); }} onDenseTap={zoomToCell} />}
        {size && prose.length > 0 && <ProseLayer cells={prose} size={size} page={page} openKey={openKey} picking={Boolean(pick)} pickHover={pick?.preview?.key ?? null}
          onPickHover={(key, byKeyboard) => { pickByKeys.current = Boolean(byKeyboard); onPickHover?.(key); }} onPickChoose={(key) => onPickChoose?.(key)} onOpen={(key) => onOpenCell?.(key)} />}
        {size && chartLabels.length > 0 && <ProseLayer cells={chartLabels} size={size} page={page} openKey={openKey} picking={Boolean(pick)} pickHover={pick?.preview?.key ?? null} label="Số trên biểu đồ" helpId="rd-chartnum-help"
          onPickHover={(key, byKeyboard) => { pickByKeys.current = Boolean(byKeyboard); onPickHover?.(key); }} onPickChoose={(key) => onPickChoose?.(key)} onOpen={(key) => onOpenCell?.(key)} />}
        {cardPlace && renderCard && <div className="rd-cellcard-anchor" style={{ left: cardPlace.left, top: cardPlace.top, "--notch": `${cardPlace.notch}px` }}>{renderCard(openCell, { narrow: false, onClose: closeCard })}</div>}
      </div>
    </div>
    {cardHere && narrow && renderCard && <div className="rd-cellsheet">{renderCard(openCell, { narrow: true, onClose: closeCard })}</div>}
    <p className="rd-sr" aria-live="polite">{live}</p>
    <div className="rd-stage-tools" role="toolbar" aria-label="Điều khiển trang">
      <button type="button" onClick={() => goToPage(Math.max(1, page - 1))} disabled={page <= 1} aria-label="Trang trước">‹</button>
      <span><span className="rd-page-word">Trang </span>{page} / {numPages || "…"}</span>
      <button type="button" onClick={() => pdf && goToPage(Math.min(pdf.numPages, page + 1))} disabled={!pdf || page >= pdf.numPages} aria-label="Trang sau">›</button>
      <i aria-hidden="true" />
      <button type="button" onClick={() => zoom(-0.15)} disabled={!scale || scale <= MIN_SCALE + 0.001} aria-label="Thu nhỏ">−</button>
      {/* The zoom level is also the "fit page" button: one control less, so the bar stays one row on a phone. */}
      <button type="button" className="rd-zoom" onClick={fitPage} aria-label={`Vừa trang${scale ? `, đang ${Math.round(scale * 100)}%` : ""}`} title="Vừa trang">{scale ? `${Math.round(scale * 100)}%` : "…"}</button>
      <button type="button" onClick={() => zoom(0.15)} disabled={!scale || scale >= MAX_SCALE - 0.001} aria-label="Phóng to">+</button>
      <div className="rd-stage-modes">
        {evidences.length > 0 && <button type="button" className="rd-tool-icon" aria-pressed={showRead} onClick={toggleRead} aria-label="Hiện số đã đọc" title="Hiện số đã đọc"><Icon name="eye" size={16} /></button>}
        {tables.length > 0 && <button type="button" className="rd-tool-icon" aria-pressed={selectMode} onClick={() => setSelectMode((value) => !value)} aria-label="Chọn nhiều ô" title="Chọn nhiều ô"><Icon name="select" size={16} /></button>}
      </div>
    </div>
  </section>;
}
