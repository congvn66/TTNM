import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { request } from "../../shared/api/client.js";
import { worksheetCellStyle, worksheetColumnWidth, worksheetDisplayValue, worksheetRowHeight } from "./workbookPresentation.js";
import { WordOriginalViewer } from "./WordOriginalViewer.jsx";
import { PdfStage } from "./PdfStage.jsx";
import { useNativeCitation } from "./useNativeCitation.js";
import { Icon } from "./Icon.jsx";
import { restoreScrollPosition, scrollPosition, useViewerPosition } from "./useViewerPosition.js";
import { scrollBehavior } from "./format.js";
import { queryCache, queryClient } from "../../shared/api/queryCache.js";

const FORMAT_LABEL = { pdf: "PDF", markdown: "Markdown", docx: "Word", xlsx: "Excel" };
const API_PATH = (report) => `/api/v1/sessions/${encodeURIComponent(report.sessionId)}/documents/${encodeURIComponent(report.id)}`;
const SOURCE_PAGE_LIMIT = 40;
const SOURCE_PAGE_CACHE_MAX = 12;
const SOURCE_PAGE_CACHE_TTL_MS = 3 * 60 * 1000;
const SOURCE_PAGE_CACHE = new Map();
const accessLostError = (error) => [401, 403, 410].includes(error?.status)
  || (error?.status === 404 && error?.code !== "XLSX_SHEET_NOT_FOUND");
let sourceEpoch = 0;
let markdownModule;
const loadMarkdown = () => markdownModule ??= import("./MarkdownProse.jsx").catch((error) => { markdownModule = null; throw error; });

// Render a small, safe subset of Markdown as React nodes, keeping the source text unchanged.
function SourceInline({ text }) {
  return String(text ?? "").split(/(\*\*[^*]+\*\*|`[^`]+`|\*[^*]+\*)/g).map((part, index) => {
    if (/^\*\*[^*]+\*\*$/.test(part)) return <strong key={index}>{part.slice(2, -2)}</strong>;
    if (/^`[^`]+`$/.test(part)) return <code key={index}>{part.slice(1, -1)}</code>;
    if (/^\*[^*]+\*$/.test(part)) return <em key={index}>{part.slice(1, -1)}</em>;
    return part;
  });
}

function clearSourceCaches() {
  sourceEpoch += 1;
  SOURCE_PAGE_CACHE.clear();
  queryClient.removeQueries({ queryKey: ["source-range"] });
}

if (typeof window !== "undefined") {
  window.addEventListener("sourcelens:identity-changed", clearSourceCaches);
  window.addEventListener("sourcelens:document-deleted", clearSourceCaches);
  if (typeof BroadcastChannel !== "undefined") {
    const channel = new BroadcastChannel("sourcelens-session-events");
    channel.onmessage = (event) => {
      if (["identity", "document-deleted"].includes(event.data?.type)) clearSourceCaches();
    };
  }
}

function sourceCacheScope(report) {
  const version = report?.version_id ?? report?.version ?? report?.id ?? "";
  const representation = report?.extraction_sha256 ?? report?.extraction_name ?? report?.representation_id ?? "";
  return `${report?.sessionId ?? ""}:${report?.id ?? ""}:${version}:${representation}`;
}

function getCachedSourcePage(scope, offset, limit) {
  const key = `${scope}:${offset}:${limit}`;
  const entry = SOURCE_PAGE_CACHE.get(key);
  if (!entry) return null;
  if (Date.now() - entry.createdAt > SOURCE_PAGE_CACHE_TTL_MS) {
    SOURCE_PAGE_CACHE.delete(key);
    return null;
  }
  SOURCE_PAGE_CACHE.delete(key);
  SOURCE_PAGE_CACHE.set(key, entry);
  return entry.page;
}

function setCachedSourcePage(scope, offset, limit, page) {
  const key = `${scope}:${offset}:${limit}`;
  SOURCE_PAGE_CACHE.delete(key);
  SOURCE_PAGE_CACHE.set(key, { page, createdAt: Date.now() });
  while (SOURCE_PAGE_CACHE.size > SOURCE_PAGE_CACHE_MAX) SOURCE_PAGE_CACHE.delete(SOURCE_PAGE_CACHE.keys().next().value);
}

function clearCachedDocumentPages(sessionId, documentId) {
  const prefix = `${sessionId}:${documentId}:`;
  for (const key of SOURCE_PAGE_CACHE.keys()) if (key.startsWith(prefix)) SOURCE_PAGE_CACHE.delete(key);
}

async function fetchSourcePage(base, scope, offset, limit, signal, force = false) {
  if (force) SOURCE_PAGE_CACHE.delete(`${scope}:${offset}:${limit}`);
  const cached = getCachedSourcePage(scope, offset, limit);
  if (cached) return cached;
  const epoch = sourceEpoch;
  const page = await request(`${base}/source?offset=${offset}&limit=${limit}`, signal ? { signal } : {});
  if (epoch === sourceEpoch && !signal?.aborted) setCachedSourcePage(scope, offset, limit, page);
  return page;
}

function sourcePageWithOffsets(page, offset) {
  return { ...page, source_regions: (page.source_regions ?? []).map((region, index) => ({ ...region, _source_offset: offset + index })) };
}

function mergeSourcePage(current, page, { advance = false } = {}) {
  if (!current) return page;
  const byId = new Map(current.source_regions.map((region) => [region.id, region]));
  for (const region of page.source_regions) byId.set(region.id, region);
  return {
    ...current,
    source_regions: [...byId.values()].sort((a, b) => (a._source_offset ?? 0) - (b._source_offset ?? 0)),
    next_offset: advance ? page.next_offset : current.next_offset,
  };
}

function nativeBlocks(regions = []) {
  const blocks = [];
  const groups = new Map();
  let previousOffset = null;
  let segment = 0;
  regions.forEach((region, index) => {
    const sourceOffset = region._source_offset ?? index;
    if (previousOffset !== null && sourceOffset > previousOffset + 1) {
      segment += 1;
      blocks.push({ type: "gap", key: `gap-${previousOffset}-${sourceOffset}`, order: previousOffset + 0.5, count: sourceOffset - previousOffset - 1 });
    }
    previousOffset = sourceOffset;
    const origin = region.origins?.[0] ?? {};
    if (region.kind === "table_cell" && ["docx_table_cell", "md_table_cell"].includes(origin.type)) {
      const tableKey = `${origin.type}:${origin.table_index ?? origin.block_index ?? origin.line_start ?? "table"}:${segment}`;
      let block = groups.get(tableKey);
      if (!block) {
        block = { type: "table", key: tableKey, order: sourceOffset, title: `Bảng ${Number(origin.table_index ?? 0) + 1}`, rows: new Map() };
        groups.set(tableKey, block);
        blocks.push(block);
      }
      const row = Number(origin.row ?? region.selector?.row ?? 1);
      const col = Number(origin.column ?? region.selector?.column ?? 1);
      if (!block.rows.has(row)) block.rows.set(row, new Map());
      block.rows.get(row).set(col, region);
      return;
    }
    blocks.push({ type: "region", key: region.id, order: sourceOffset, region });
  });
  return blocks.sort((a, b) => (a.region?._source_offset ?? a.order) - (b.region?._source_offset ?? b.order));
}

function locationLabel(region) {
  const origin = region?.origins?.[0] ?? {};
  if (origin.type === "xlsx_cell") return `${origin.sheet_name}!${origin.cell}`;
  if (origin.type === "xlsx_range") return `${origin.sheet_name}!${origin.range}`;
  if (origin.type === "md_span") return `Dòng ${origin.line_start}${origin.line_end !== origin.line_start ? `–${origin.line_end}` : ""}`;
  if (origin.type === "docx_block") return `Đoạn ${origin.paragraph_index}`;
  if (origin.type === "docx_table_cell") return `Bảng ${Number(origin.table_index ?? 0) + 1} · hàng ${origin.row} · cột ${origin.column}`;
  if (origin.type === "md_table_cell") return `Bảng · hàng ${origin.row} · cột ${origin.column}`;
  return region?.label || "Nội dung tài liệu";
}

function columnNumber(value) {
  let result = 0;
  for (const char of String(value ?? "").toUpperCase()) result = result * 26 + char.charCodeAt(0) - 64;
  return result;
}

function columnName(value) {
  let number = value;
  let result = "";
  while (number > 0) {
    const remainder = (number - 1) % 26;
    result = String.fromCharCode(65 + remainder) + result;
    number = Math.floor((number - 1) / 26);
  }
  return result;
}

function cellPosition(address) {
  const match = String(address ?? "").match(/^\$?([A-Z]{1,3})\$?([1-9]\d{0,6})$/i);
  if (!match) return null;
  const point = { col: columnNumber(match[1]), row: Number(match[2]) };
  return point.col <= 16_384 && point.row <= 1_048_576 ? point : null;
}

function rangeAround(address) {
  const point = cellPosition(address);
  if (!point) return "A1:P32";
  const startCol = Math.min(16_384 - 7, Math.max(1, point.col - 3));
  const endCol = startCol + 7;
  const startRow = Math.min(1_048_576 - 11, Math.max(1, point.row - 4));
  return `${columnName(startCol)}${startRow}:${columnName(endCol)}${Math.min(1_048_576, startRow + 11)}`;
}

function cellContains(range, address) {
  const [first, last = first] = String(range ?? "A1").split(":");
  const a = cellPosition(first), b = cellPosition(last), p = cellPosition(address);
  return Boolean(a && b && p && p.row >= a.row && p.row <= b.row && p.col >= a.col && p.col <= b.col);
}

function renderNativeTable(block, activeId, choose) {
  const entries = [...block.rows].sort(([a], [b]) => a - b);
  const maxColumn = Math.max(1, ...entries.flatMap(([, columns]) => [...columns].map(([column, region]) => column + Math.max(1, Number(region.origins?.[0]?.column_span ?? 1)) - 1)));
  const coveredUntil = new Map();
  return <div className="rd-native-table-scroll"><table className="rd-native-table" aria-label={block.title}><tbody>
    {entries.map(([rowNo, columns]) => {
      const cells = [];
      for (let col = 1; col <= maxColumn; col += 1) {
        if ((coveredUntil.get(col) ?? 0) >= rowNo) continue;
        const region = columns.get(col);
        if (!region) { cells.push(<td key={`empty-${rowNo}-${col}`} aria-hidden="true" />); continue; }
        const origin = region.origins?.[0] ?? {};
        const rowSpan = Math.max(1, Number(origin.row_span ?? 1));
        const colSpan = Math.max(1, Number(origin.column_span ?? 1));
        const header = Boolean(origin.is_header);
        for (let mergedCol = col; mergedCol < col + colSpan; mergedCol += 1) coveredUntil.set(mergedCol, Math.max(coveredUntil.get(mergedCol) ?? 0, rowNo + rowSpan - 1));
        const Cell = header ? "th" : "td";
        cells.push(<Cell key={region.id} scope={header ? "col" : undefined} rowSpan={rowSpan} colSpan={colSpan} data-source-region={region.id} data-source-offset={region._source_offset} className={activeId === region.id ? "focused" : ""}>
          <button type="button" onClick={() => choose(region)} aria-label={`${locationLabel(region)}: ${region.text || "ô trống"}`}>{region.text ? <SourceInline text={region.text} /> : <span className="rd-native-empty-cell">—</span>}</button>
        </Cell>);
        col += colSpan - 1;
      }
      return <tr key={rowNo}><th scope="row">{rowNo}</th>{cells}</tr>;
    })}
  </tbody></table></div>;
}

function mergeBounds(ref) {
  const [first, last = first] = String(ref ?? "").split(":");
  const a = cellPosition(first), b = cellPosition(last);
  return a && b && a.row <= b.row && a.col <= b.col ? { first: `${columnName(a.col)}${a.row}`, row: a.row, col: a.col, rowSpan: b.row - a.row + 1, colSpan: b.col - a.col + 1 } : null;
}

function SourceToolbar({ report, title, subtitle, children }) {
  const formatLabel = FORMAT_LABEL[report.source_format ?? "pdf"] ?? "Tệp";
  return <header className="rd-native-toolbar">
    <div className="rd-native-file"><span className={`rd-format-mark ${report.source_format ?? "pdf"}`}>{formatLabel.slice(0, 3).toUpperCase()}</span>
      <span><b title={report.file_name}>{title || report.file_name}</b><small>{subtitle || `${formatLabel} · Tài liệu gốc`}</small></span>
    </div>
    <div className="rd-native-tools">{children}</div>
  </header>;
}

function NativeTextViewer({ report, memory, initialView, source, focus, onFocus, onClearFocus, loading, error, retry, onMore, moreLoading, moreError, accessLost, citation }) {
  const scrollRef = useRef(null);
  const blocks = useMemo(() => nativeBlocks(source?.source_regions), [source?.source_regions]);
  const [outlineOpen, setOutlineOpen] = useState(false);
  const [showLocations, setShowLocations] = useState(false);
  const [textSize, setTextSize] = useState(16);
  const [MarkdownBody, setMarkdownBody] = useState(null);
  const [formatterError, setFormatterError] = useState(false);
  const [formatterAttempt, setFormatterAttempt] = useState(0);
  useEffect(() => {
    if (report.source_format !== "markdown") return undefined;
    let current = true;
    setFormatterError(false);
    loadMarkdown().then((module) => { if (current) setMarkdownBody(() => module.default); }).catch(() => { if (current) setFormatterError(true); });
    return () => { current = false; };
  }, [report.source_format, formatterAttempt]);
  const headings = blocks.filter((block) => block.type === "region" && block.region.kind === "heading");
  const moreSentinel = useRef(null);
  // Read the next source window only when approaching its end, never the whole file eagerly.
  // Disjoint citation windows stay explicit, avoiding insertion above the current reading anchor.
  useEffect(() => {
    if (!source || source.next_offset == null || loading || moreLoading || moreError || blocks.some((block) => block.type === "gap") || typeof IntersectionObserver === "undefined") return undefined;
    let active = true;
    const observer = new IntersectionObserver((entries) => {
      if (active && entries.some((entry) => entry.isIntersecting)) { active = false; observer.disconnect(); onMore(); }
    }, { root: scrollRef.current, rootMargin: "0px 0px 240px 0px" });
    if (moreSentinel.current) observer.observe(moreSentinel.current);
    return () => { active = false; observer.disconnect(); };
  }, [source?.next_offset, loading, moreLoading, moreError, blocks, onMore]);
  const jumpToHeading = (id) => {
    const target = scrollRef.current?.querySelector(`[data-source-region="${CSS.escape(id)}"]`);
    target?.scrollIntoView({ block: "start", behavior: scrollBehavior() });
    target?.querySelector("button")?.focus({ preventScroll: true });
    if (window.matchMedia?.("(max-width: 700px)").matches) setOutlineOpen(false);
  };
  const anchorNodes = useRef([]);
  useLayoutEffect(() => { anchorNodes.current = [...(scrollRef.current?.querySelectorAll("[data-source-region]") ?? [])]; }, [blocks]);
  const [positionNote, setPositionNote] = useState("");
  const focusedRegion = citation?.region;
  const viewPosition = useViewerPosition({ memory, kind: "nativeText", initial: initialView, scrollRef,
    ready: Boolean(source) && (report.source_format !== "markdown" || Boolean(MarkdownBody) || formatterError), priority: Boolean(focus?.source_region_id),
    capture: (node) => {
      const top = node.getBoundingClientRect().top;
      const nodes = anchorNodes.current;
      let low = 0, high = nodes.length - 1, index = 0;
      while (low <= high) {
        const middle = Math.floor((low + high) / 2);
        if (nodes[middle].getBoundingClientRect().top <= top) { index = middle; low = middle + 1; }
        else high = middle - 1;
      }
      if (nodes[index]?.getBoundingClientRect().bottom <= top && index + 1 < nodes.length) index += 1;
      const item = nodes[index];
      return item ? { representation: sourceCacheScope(report), anchorId: item.dataset.sourceRegion,
        sourceOffset: Number(item.dataset.sourceOffset), offset: item.getBoundingClientRect().top - top } : null;
    },
    restore: (node, value) => {
      const item = node.querySelector(`[data-source-region="${CSS.escape(value.anchorId)}"]`);
      if (item) node.scrollTop += item.getBoundingClientRect().top - node.getBoundingClientRect().top - (value.offset || 0);
      else { node.scrollTop = 0; setPositionNote("Đang hiển thị phần đầu tài liệu. Vị trí đọc trước đó không còn sẵn sàng."); }
    },
  });

  useEffect(() => {
    const id = focus?.source_region_id;
    if (!id || !["ready", "excerpt"].includes(citation?.status)) return;
    const frame = window.requestAnimationFrame(() => {
      const target = scrollRef.current?.querySelector(`[data-source-region="${CSS.escape(id)}"]`)
        ?? scrollRef.current?.querySelector(`[data-citation-preview="${CSS.escape(id)}"]`);
      target?.scrollIntoView({ block: "center", behavior: scrollBehavior() });
    });
    return () => window.cancelAnimationFrame(frame);
  }, [focus?.nonce, focus?.source_region_id, citation?.status, focusedRegion, blocks]);

  const choose = (region) => onFocus({
    source_region_id: region.id,
    origins: region.origins ?? [],
    selector: region.selector,
    quote: region.text,
    label: locationLabel(region),
    key: region.id,
  });

  return <div className="rd-native rd-native-text">
    <SourceToolbar report={report} subtitle={`${FORMAT_LABEL[report.source_format] ?? "Tài liệu"} · Nội dung tài liệu`}>
      {focus?.source_region_id && <button className="rd-button" type="button" onClick={onClearFocus}>Bỏ chọn căn cứ</button>}
      <button className="rd-button" type="button" onClick={() => { viewPosition.remember(); retry(); }} disabled={loading}><Icon name="refresh" size={16} /> Làm mới</button>
    </SourceToolbar>
    <div className="rd-text-controls" role="group" aria-label="Tùy chọn đọc tài liệu">
      <button type="button" className="rd-button" aria-expanded={outlineOpen} aria-controls="rd-document-outline" onClick={() => setOutlineOpen((value) => !value)}><Icon name="sidebar" size={16} />Mục lục</button>
      <label>Cỡ chữ<select aria-label="Cỡ chữ tài liệu" value={textSize} onChange={(event) => setTextSize(Number(event.target.value))}>{[14, 16, 18, 20].map((size) => <option key={size} value={size}>{size} px</option>)}</select></label>
      <button type="button" className="rd-button rd-source-location-toggle" aria-pressed={showLocations} onClick={() => setShowLocations((value) => !value)}><Icon name="select" size={16} />Vị trí nguồn</button>
    </div>
    {outlineOpen && <nav id="rd-document-outline" className="rd-document-outline" aria-label="Mục lục tài liệu"><p>Các mục trong phần đã tải</p>{headings.length ? headings.map(({ region }) => <button key={region.id} type="button" onClick={() => jumpToHeading(region.id)} style={{ "--heading-depth": Math.min(4, (region.origins?.[0]?.heading_path?.length ?? 1) - 1) }}>{region.text}</button>) : <span>Phần đang mở chưa có tiêu đề. Bạn có thể tải thêm nội dung bên dưới.</span>}</nav>}
    {formatterError && <div className="rd-native-refresh" role="status"><span>Đang hiển thị bản văn bản. Chưa tải được định dạng Markdown.</span><button type="button" className="rd-button" onClick={() => setFormatterAttempt((value) => value + 1)}>Thử tải định dạng</button></div>}
    {loading && source && <p className="rd-native-refresh" role="status"><span className="rd-spinner" aria-hidden="true" />Đang cập nhật nội dung…</p>}
    {error && source && <div className="rd-native-refresh error" role="alert"><span>Chưa cập nhật được nội dung. Bạn vẫn có thể đọc phần đã mở.</span><button className="rd-button" type="button" onClick={retry}>Thử lại</button></div>}
    {citation?.status === "loading" && <p className="rd-native-refresh" role="status"><span className="rd-spinner" aria-hidden="true" />Đang mở vị trí được trích dẫn…</p>}
    {["error", "excerpt"].includes(citation?.status) && <div className="rd-native-refresh error" role={citation.status === "error" ? "alert" : "status"}>
      <span>{citation.status === "excerpt" ? "Đã xác minh đoạn trích, nhưng chưa mở được vị trí trong tài liệu. Đoạn trích được hiển thị bên dưới." : "Chưa mở được vị trí trích dẫn. Bạn vẫn có thể đọc phần tài liệu đã mở."}</span>
      <button type="button" className="rd-button" onClick={() => { scrollRef.current?.focus({ preventScroll: true }); citation.retry(); }}>Thử mở vị trí</button>
    </div>}
    <div className="rd-native-scroll" role="region" aria-label="Nội dung tài liệu" aria-busy={loading || (report.source_format === "markdown" && !MarkdownBody && !formatterError)} tabIndex={0} ref={scrollRef} onScroll={viewPosition.onScroll}>
      {positionNote && <p className="rd-history-position" role="status">{positionNote}</p>}
      {loading && !source && <div className="rd-native-state"><span className="rd-spinner" /> Đang mở tài liệu…</div>}
      {error && !source && <div className="rd-native-state error" role="alert"><b>Chưa mở được tài liệu</b><span>{accessLost ? "Tài liệu không còn truy cập được. Chọn tài liệu khác hoặc thử mở lại." : "Kiểm tra kết nối và thử mở lại nội dung."}</span><button type="button" className="rd-button" onClick={retry}>Thử lại</button></div>}
      {source && <article className={`rd-native-paper ${report.source_format}${showLocations ? " show-source-locations" : ""}`} style={{ "--reading-size": `${textSize}px` }}>
        <div className="rd-native-paper-head"><span>{FORMAT_LABEL[report.source_format]}</span><h1>{report.file_name}</h1></div>
        {focusedRegion && !source.source_regions?.some((item) => item.id === focusedRegion.id) && <section className="rd-native-citation-focus" data-citation-preview={focusedRegion.id} aria-label="Đoạn trích đã xác minh">
          <small>CĂN CỨ ĐƯỢC TRÍCH · {locationLabel(focusedRegion)}</small><p>{focusedRegion.text ?? focusedRegion.value ?? "Nguồn không có nội dung văn bản."}</p>
        </section>}
        {blocks.map((block) => block.type === "gap" ? <div className="rd-native-gap" key={block.key} role="note">Đã lược qua {block.count} đoạn nguồn chưa tải. Dùng “Tải thêm nội dung” để tiếp tục đọc theo thứ tự.</div>
          : block.type === "table" ? <section className="rd-native-table-wrap" key={block.key}>
          <h2>{block.title}</h2>{renderNativeTable(block, focus?.source_region_id, choose)}
        </section> : <section key={block.key} data-source-region={block.region.id} data-source-offset={block.region._source_offset} className={`rd-native-region kind-${block.region.kind}${focus?.source_region_id === block.region.id ? " focused" : ""}`}>
        {block.region.kind === "heading" ? <h2><button type="button" className="rd-native-heading" onClick={() => choose(block.region)}>{block.region.text}</button></h2>
            : report.source_format === "markdown" ? <div className="rd-native-prose-region">
              <button type="button" className="rd-native-source-pick" aria-label={`Chọn căn cứ · ${locationLabel(block.region)}`} onClick={() => choose(block.region)} title={`Chọn làm căn cứ · ${locationLabel(block.region)}`}><Icon name="select" size={14} /><small>{locationLabel(block.region)}</small></button>
              <div className="rd-markdown-prose">{block.region.kind === "code" ? <pre tabIndex={0} aria-label="Khối mã trong tài liệu"><code>{block.region.text}</code></pre> : MarkdownBody ? <MarkdownBody text={block.region.text} /> : <p>{block.region.text}</p>}</div>
            </div> : <button type="button" className="rd-native-region-content" onClick={() => choose(block.region)}><small>{locationLabel(block.region)}</small><span>{block.region.text}</span></button>}
        </section>)}
        {blocks.length === 0 && <p className="rd-native-empty">Tài liệu chưa có nội dung văn bản có thể hiển thị.</p>}
        {source.next_offset != null && <div className="rd-native-more" ref={moreSentinel}>
          {moreError && <p role="alert">Chưa tải được nội dung tiếp theo. Phần đã mở vẫn được giữ.</p>}
          <button className="rd-button" type="button" onClick={onMore} disabled={moreLoading || loading}>{moreLoading ? "Đang tải…" : moreError ? "Thử tải tiếp" : "Tải thêm nội dung"}</button>
        </div>}
      </article>}
    </div>
  </div>;
}

function WorkbookViewer({ report, memory, source, focus, onFocus, onClearFocus, loadingSource, sourceError, retrySource, accessLost, onAccessLost }) {
  const base = API_PATH(report);
  const sheets = source?.manifest?.sheets ?? [];
  const initialView = useMemo(() => {
    const value = memory?.read().workbook;
    return value?.representation === sourceCacheScope(report) && typeof value.sheet === "string" && /^[A-Z]{1,3}[1-9]\d{0,6}(?::[A-Z]{1,3}[1-9]\d{0,6})?$/.test(value.range)
      ? value : null;
  }, [memory]);
  const scrollRef = useRef(null);
  const [positionNote, setPositionNote] = useState("");
  const [sheet, setSheet] = useState(initialView?.sheet ?? "");
  const [range, setRange] = useState(initialView?.range ?? "A1:P32");
  const [rangeInput, setRangeInput] = useState(initialView?.range ?? "A1:P32");
  const [windowData, setWindowData] = useState(null);
  const [wrapCells, setWrapCells] = useState(false);
  const [compactRows, setCompactRows] = useState(false);
  const [showHidden, setShowHidden] = useState(false);
  const [loadingRange, setLoadingRange] = useState(false);
  const [rangeError, setRangeError] = useState("");
  const [citationIssue, setCitationIssue] = useState("");
  const lastRangeRequest = useRef(null);
  const [activeCell, setActiveCell] = useState(initialView?.activeCell ?? "");
  const scrollToActive = useRef(false);
  const requestSeq = useRef(0);
  const rangeController = useRef(null);
  const pendingFocusRange = useRef(null);
  const visibleSheets = sheets.filter((item) => item.state === "visible");
  const focusedHiddenSheet = sheets.find((item) => item.name === sheet && item.state !== "visible");
  const viewPosition = useViewerPosition({ memory, kind: "workbook", initial: initialView, scrollRef,
    ready: Boolean(source && windowData && windowData.sheet_name === sheet && windowData.cell_range === range),
    priority: Boolean(focus?.source_region_id || positionNote),
    capture: (node) => ({ representation: sourceCacheScope(report), sheet, range, activeCell, ...scrollPosition(node) }),
    restore: restoreScrollPosition,
  });

  useEffect(() => {
    const first = sheets.find((item) => item.state === "visible");
    const citedSheet = (focus?.origins ?? []).find((item) => item.type === "xlsx_cell" || item.type === "xlsx_range")?.sheet_name;
    if (first && (!sheets.some((item) => item.name === sheet) || (focusedHiddenSheet && citedSheet !== sheet))) {
      if (sheet) {
        setRange("A1:P32"); setRangeInput("A1:P32"); setActiveCell("");
        setPositionNote("Trang tính trước đó không còn hiển thị. Đã mở trang tính đầu tiên.");
      }
      setSheet(first.name);
    }
  }, [sheets, sheet, focus?.source_region_id]);

  useEffect(() => {
    if (source) return;
    requestSeq.current += 1; rangeController.current?.abort(); pendingFocusRange.current = null;
    setLoadingRange(false); setCitationIssue(""); setWindowData(null);
    setRangeError("");
  }, [source]);

  const loadRange = useCallback(async (sheetName = sheet, cellRange = range, force = false) => {
    if (!sheetName) return;
    lastRangeRequest.current = { sheet: sheetName, range: cellRange };
    rangeController.current?.abort();
    const controller = new AbortController();
    rangeController.current = controller;
    const seq = ++requestSeq.current;
    setLoadingRange(true); setRangeError("");
    try {
      const query = new URLSearchParams({ cell_range: cellRange });
      const result = await queryCache(["source-range", sourceCacheScope(report), sheetName, cellRange],
        (signal) => request(`${base}/sheets/${encodeURIComponent(sheetName)}/range?${query}`, { signal }),
        { staleTime: 60_000, gcTime: 180_000, force });
      if (controller.signal.aborted) return;
      if (result?.sheet_name !== sheetName) throw new Error("Vùng ô nhận được không thuộc trang tính đã chọn. Hãy thử mở lại.");
      if (seq === requestSeq.current) { setWindowData(result); setRange(cellRange); setRangeInput(cellRange); }
    } catch (reason) {
      if (reason?.name !== "AbortError" && !controller.signal.aborted && seq === requestSeq.current) {
        if (accessLostError(reason)) { setWindowData(null); setActiveCell(""); onAccessLost(reason); }
        else setRangeError(reason.message || "Không đọc được vùng ô này.");
      }
    } finally { if (seq === requestSeq.current) setLoadingRange(false); }
  }, [base, sheet, range, onAccessLost]);

  useEffect(() => () => {
    requestSeq.current += 1;
    rangeController.current?.abort();
  }, []);

  useEffect(() => {
    if (!sheet || !source) return;
    const citedSheet = (focus?.origins ?? []).find((item) => item.type === "xlsx_cell" || item.type === "xlsx_range")?.sheet_name;
    if (!sheets.some((item) => item.name === sheet && (item.state === "visible" || citedSheet === sheet))) return;
    const targetRange = pendingFocusRange.current;
    pendingFocusRange.current = null;
    loadRange(sheet, targetRange ?? range);
  }, [sheet, source]);

  useEffect(() => {
    if (!source) return;
    const origin = (focus?.origins ?? []).find((item) => item.type === "xlsx_cell" || item.type === "xlsx_range");
    setCitationIssue("");
    if (!origin) return;
    const version = report.version_id ?? report.document_version_id;
    const address = origin.cell ?? origin.range?.split(":")[0];
    const point = cellPosition(address);
    const invalid = focus?.document_version_id && version && focus.document_version_id !== version
      ? "Trích dẫn thuộc phiên bản tài liệu khác. Mở câu trả lời tương ứng với tài liệu hiện tại."
      : !sheets.some((item) => item.name === origin.sheet_name)
        ? "Trang tính được trích dẫn không còn trong tài liệu. Bạn vẫn có thể xem trang tính đang mở."
        : !point ? "Địa chỉ ô được trích dẫn không hợp lệ. Hãy chọn căn cứ khác trong câu trả lời." : "";
    if (invalid) {
      pendingFocusRange.current = null; scrollToActive.current = false; setActiveCell(""); setCitationIssue(invalid);
      return;
    }
    if (origin.sheet_name !== sheet) { requestSeq.current += 1; rangeController.current?.abort(); }
    setSheet(origin.sheet_name);
    scrollToActive.current = true;
    const normalized = `${columnName(point.col)}${point.row}`;
    setActiveCell(normalized);
    const targetRange = rangeAround(normalized);
    if (origin.sheet_name !== sheet) pendingFocusRange.current = targetRange;
    else if (!cellContains(range, normalized)) loadRange(origin.sheet_name, targetRange);
  }, [focus?.nonce, focus?.source_region_id, source]);

  const chooseSheet = (name, keyboard = false) => {
    if (sheet !== name) {
      requestSeq.current += 1; rangeController.current?.abort();
      setWindowData(null);
    }
    pendingFocusRange.current = null; setCitationIssue(""); setPositionNote("");
    setSheet(name); scrollToActive.current = false; setActiveCell(""); onClearFocus();
    if (keyboard) window.requestAnimationFrame(() => scrollRef.current?.closest(".rd-native")?.querySelector(`[data-sheet-tab="${CSS.escape(name)}"]`)?.focus());
  };
  const sheetKey = (event, index) => {
    const last = visibleSheets.length - 1;
    const next = event.key === "Home" ? 0 : event.key === "End" ? last : event.key === "ArrowRight" ? (index + 1) % visibleSheets.length : event.key === "ArrowLeft" ? (index + last) % visibleSheets.length : null;
    if (next === null) return;
    event.preventDefault(); chooseSheet(visibleSheets[next].name, true);
  };
  const cells = source && windowData?.sheet_name === sheet ? windowData.cells ?? [] : [];
  const gridColumns = source && windowData?.range
    ? Array.from({ length: windowData.range.column_end - windowData.range.column_start + 1 }, (_, index) => windowData.range.column_start + index)
    : [];
  const rows = useMemo(() => {
    const map = new Map();
    for (const cell of cells) {
      const position = cellPosition(cell.origins?.[0]?.cell);
      if (!position) continue;
      if (!map.has(position.row)) map.set(position.row, []);
      map.get(position.row).push({ cell, ...position });
    }
    return [...map].sort(([a], [b]) => a - b);
  }, [cells]);
  const presentation = windowData?.presentation;
  const focusedPoint = focus?.source_region_id ? cellPosition(activeCell) : null;
  const hiddenRow = (row) => Boolean(presentation?.rows?.[row]?.hidden);
  const hiddenColumn = (column) => Boolean(presentation?.columns?.[column]?.hidden);
  // A citation may reveal its hidden row/column without changing the workbook.
  const rowVisible = (row) => showHidden || !hiddenRow(row) || row === focusedPoint?.row;
  const columnVisible = (column) => showHidden || !hiddenColumn(column) || column === focusedPoint?.col;
  const visibleColumns = gridColumns.filter(columnVisible);
  const visibleRows = rows.filter(([row]) => rowVisible(row));
  const hasHidden = gridColumns.some(hiddenColumn) || rows.some(([row]) => hiddenRow(row));
  const revealedCitation = focusedPoint && !showHidden && (hiddenRow(focusedPoint.row) || hiddenColumn(focusedPoint.col));
  const cellsByAddress = useMemo(() => new Map(cells.map((cell) => [cell.origins?.[0]?.cell, cell])), [cells]);
  const mergeMap = useMemo(() => {
    const starts = new Map();
    const covered = new Set();
    const windowBounds = mergeBounds(windowData?.cell_range ?? range);
    if (!windowBounds) return { starts, covered };
    for (const ref of windowData?.merged_ranges ?? []) {
      const bounds = mergeBounds(ref);
      if (!bounds) continue;
      // Work only over the visible window, even if a merge spans a million rows.
      const rowStart = Math.max(bounds.row, windowBounds.row);
      const rowEnd = Math.min(bounds.row + bounds.rowSpan, windowBounds.row + windowBounds.rowSpan);
      const colStart = Math.max(bounds.col, windowBounds.col);
      const colEnd = Math.min(bounds.col + bounds.colSpan, windowBounds.col + windowBounds.colSpan);
      if (rowStart >= rowEnd || colStart >= colEnd) continue;
      const mergeRows = Array.from({length: rowEnd-rowStart}, (_, index) => rowStart+index).filter(rowVisible);
      const mergeColumns = Array.from({length: colEnd-colStart}, (_, index) => colStart+index).filter(columnVisible);
      if (!mergeRows.length || !mergeColumns.length) continue;
      const visibleAnchor = `${columnName(mergeColumns[0])}${mergeRows[0]}`;
      starts.set(visibleAnchor, { rowSpan: mergeRows.length, colSpan: mergeColumns.length,
        anchor: bounds.first, clipped: !cellsByAddress.has(bounds.first), ref });
      for (const row of mergeRows) {
        for (const col of mergeColumns) {
          const address = `${columnName(col)}${row}`;
          if (address !== visibleAnchor) covered.add(address);
        }
      }
    }
    return { starts, covered };
  }, [windowData, range, showHidden, focusedPoint?.row, focusedPoint?.col, cellsByAddress]);
  const activeMerge = (windowData?.merged_ranges ?? []).find((ref) => activeCell && cellContains(ref, activeCell));
  const activeAnchor = activeMerge?.split(":")[0] ?? activeCell;
  const activeValue = cells.find((cell) => cell.origins?.[0]?.cell === activeAnchor);

  useEffect(() => {
    if (!activeCell || loadingRange || !scrollToActive.current) return undefined;
    const frame = window.requestAnimationFrame(() => {
      const cell = scrollRef.current?.querySelector(`[data-xlsx-cell="${CSS.escape(activeAnchor)}"]`)
        ?? scrollRef.current?.querySelector(`[data-merge-anchor="${CSS.escape(activeAnchor)}"]`);
      if (cell) { scrollToActive.current = false; cell.scrollIntoView({ block: "center", inline: "center", behavior: scrollBehavior() }); }
    });
    return () => window.cancelAnimationFrame(frame);
  }, [activeCell, activeAnchor, windowData, loadingRange]);

  const chooseCell = (cell) => {
    const origin = cell.origins?.[0] ?? {};
    scrollToActive.current = true;
    setActiveCell(origin.cell ?? "");
    onFocus({ source_region_id: cell.id, origins: cell.origins ?? [], selector: cell.selector, label: `${origin.sheet_name}!${origin.cell}`, value: cell.value, formula: cell.formula, key: cell.id });
  };

  return <div className={`rd-native rd-native-xlsx${windowData?.presentation ? " original-format" : ""}${wrapCells ? " wrap-cells" : ""}${compactRows ? " compact-rows" : ""}`}>
    <SourceToolbar report={report} subtitle={`${sheets.length} trang tính · Chọn vùng cần xem`}>
      {focus?.source_region_id && <button className="rd-button" type="button" onClick={onClearFocus}>Bỏ chọn ô</button>}
      <button className="rd-button" type="button" onClick={() => { viewPosition.remember(); retrySource(); }} disabled={loadingSource}><Icon name="refresh" size={16} /> Làm mới</button>
    </SourceToolbar>
    <div className="rd-xlsx-toolbar">
      <label>Trang tính<select value={sheet} onChange={(event) => chooseSheet(event.target.value)} disabled={!visibleSheets.length}>
        {focusedHiddenSheet && <option value={focusedHiddenSheet.name} disabled>{focusedHiddenSheet.name} · ẩn (đang mở từ trích dẫn)</option>}
        {visibleSheets.map((item) => <option key={item.name} value={item.name}>{item.name}</option>)}
      </select></label>
      <form onSubmit={(event) => { event.preventDefault(); setActiveCell(""); onClearFocus(); loadRange(sheet, rangeInput.trim().toUpperCase()); }}>
        <label htmlFor="rd-xlsx-range">Địa chỉ ô</label><input id="rd-xlsx-range" value={rangeInput} onChange={(event) => setRangeInput(event.target.value)} placeholder="A1:P32" />
        <button className="rd-button primary" disabled={loadingRange || !sheet}>Xem vùng</button>
      </form>
      <div className="rd-xlsx-view-options" role="group" aria-label="Hiển thị bảng tính">{hasHidden && <button type="button" className="rd-button" aria-pressed={showHidden} onClick={() => setShowHidden((value) => !value)}>Hiện hàng/cột ẩn</button>}<button type="button" className="rd-button" aria-pressed={wrapCells} onClick={() => setWrapCells((value) => !value)}>Ngắt dòng ô</button><button type="button" className="rd-button" aria-pressed={compactRows} onClick={() => setCompactRows((value) => !value)}>Hàng gọn</button></div>
    </div>
    {loadingSource && !source && <div className="rd-native-loading" role="status"><span className="rd-spinner" /> Đang mở bảng tính…</div>}
    {loadingSource && source && <p className="rd-native-refresh" role="status"><span className="rd-spinner" aria-hidden="true" />Đang cập nhật bảng tính…</p>}
    {sourceError && <div className="rd-native-refresh error" role="alert"><span>{accessLost ? "Tài liệu không còn truy cập được. Chọn tài liệu khác hoặc thử mở lại." : source ? "Chưa cập nhật được bảng tính. Phần đã mở vẫn được giữ." : "Chưa mở được bảng tính. Kiểm tra kết nối rồi thử lại."}</span><button type="button" className="rd-button" onClick={retrySource}>Thử lại</button></div>}
    {citationIssue && <p className="rd-native-refresh error" role="alert">{citationIssue}</p>}
    {rangeError && <div className="rd-native-refresh error" role="alert"><span>{rangeError}</span><button type="button" className="rd-button" onClick={() => { const target = lastRangeRequest.current; if (target) { scrollRef.current?.focus({ preventScroll: true }); loadRange(target.sheet, target.range, true); } }} disabled={loadingRange}>Thử mở vùng ô</button></div>}
    {loadingRange && <div className="rd-native-loading" role="status"><span className="rd-spinner" /> Đang mở vùng ô…</div>}
    <div className="rd-xlsx-sheet-tabs" role="tablist" aria-label="Các trang tính trong bảng tính">
      {visibleSheets.map((item, index) => <button key={item.name} type="button" role="tab" data-sheet-tab={item.name} tabIndex={sheet === item.name || (focusedHiddenSheet && index === 0) ? 0 : -1} aria-selected={sheet === item.name} className={sheet === item.name ? "active" : ""} onClick={() => chooseSheet(item.name)} onKeyDown={(event) => sheetKey(event, index)}>{item.name}</button>)}
      {focusedHiddenSheet && <button key={focusedHiddenSheet.name} type="button" role="tab" aria-selected="true" className="active" disabled>{focusedHiddenSheet.name} · ẩn</button>}
    </div>
    {source && !visibleSheets.length && !focusedHiddenSheet && <div className="rd-native-state" role="status">Tài liệu không có trang tính đang hiển thị. Bạn có thể mở trang tính ẩn từ trích dẫn cụ thể trong câu trả lời.</div>}
    {positionNote && <p className="rd-history-position" role="status">{positionNote}</p>}
    {revealedCitation && <p className="rd-native-refresh" role="status">Ô {activeCell} nằm trong hàng hoặc cột ẩn. Tạm hiển thị để bạn kiểm tra căn cứ; tệp gốc được giữ nguyên.</p>}
    <div className="rd-xlsx-formula-bar" aria-label="Nội dung ô đang chọn"><b>{activeCell ? `${sheet}!${activeCell}` : "Chọn một ô"}</b><span aria-hidden="true">fx</span><output>{activeValue?.formula ?? activeValue?.value ?? (activeCell ? "Ô không có giá trị được lưu" : "Giá trị và công thức sẽ hiển thị tại đây")}</output></div>
    <div className="rd-xlsx-grid-wrap" role="region" aria-label="Vùng ô đang xem" tabIndex={0} ref={scrollRef} onScroll={viewPosition.onScroll} aria-busy={loadingRange}>
      {rows.length > 0 && <table className="rd-xlsx-grid" aria-label={`Vùng ${windowData.sheet_name}!${windowData.cell_range}`} style={windowData.presentation ? { width: `${44 + visibleColumns.reduce((sum, column) => sum + worksheetColumnWidth(windowData.presentation, column), 0)}px` } : undefined}>{windowData.presentation && <colgroup><col style={{ width: 44 }} />{visibleColumns.map((column) => <col key={column} style={{ width: worksheetColumnWidth(windowData.presentation, column) }} />)}</colgroup>}<thead><tr><th scope="col">#</th>{visibleColumns.map((column) => <th key={column} scope="col">{columnName(column)}</th>)}</tr></thead><tbody>
        {visibleRows.map(([rowNumber, rowCells]) => <tr key={rowNumber} style={windowData.presentation ? { height: worksheetRowHeight(windowData.presentation, rowNumber) } : undefined}><th scope="row">{rowNumber}</th>
          {rowCells.filter(({ col }) => columnVisible(col)).map(({ cell, row, col }) => {
            const address = cell.origins?.[0]?.cell;
            if (mergeMap.covered.has(address)) return null;
            const merge = mergeMap.starts.get(address);
            const displayedCell = merge ? cellsByAddress.get(merge.anchor) ?? cell : cell;
            const originalStyle = worksheetCellStyle(windowData.presentation, merge?.anchor ?? address);
            return <td key={address} style={originalStyle} data-xlsx-cell={address} data-merge-anchor={merge?.anchor} className={`${activeAnchor === address || (merge && activeAnchor === merge.anchor) || (!citationIssue && focus?.source_region_id === cell.id) ? "focused" : ""}${cell.value_kind === "formula" ? " formula" : ""}${["number", "formula"].includes(cell.value_kind) ? " numeric" : ""}`} rowSpan={merge?.rowSpan} colSpan={merge?.colSpan}>
              <button type="button" onClick={() => merge?.clipped ? loadRange(sheet, rangeAround(merge.anchor)) : chooseCell(displayedCell)} aria-label={merge?.clipped ? `Mở ô gốc ${merge.anchor} của vùng gộp ${merge.ref}` : `${merge?.anchor ?? address}: ${displayedCell.formula ? `công thức ${displayedCell.formula}, giá trị ${displayedCell.value ?? "chưa có kết quả lưu"}` : displayedCell.value ?? "ô trống"}`}>
                {merge?.clipped && <small>{merge.anchor} · vùng gộp</small>}<span>{merge?.clipped ? "Mở ô gốc" : worksheetDisplayValue(displayedCell)}</span>
              </button>
            </td>;
          })}
        </tr>)}
      </tbody></table>}
      {!loadingRange && !rangeError && !rows.length && <div className="rd-native-empty">Chọn trang tính và vùng ô để xem dữ liệu.</div>}
    </div>
    {activeCell && source && windowData?.sheet_name === sheet && <aside className="rd-xlsx-cell-detail" aria-live="polite">
      <span>{activeValue?.formula ? `Giá trị: ${activeValue.value ?? "chưa có kết quả lưu"}` : activeMerge && !activeValue ? "Ô gốc nằm ngoài vùng đang mở." : "Chi tiết ô đã chọn"}</span>
      {activeValue?.number_format && <small>Định dạng ô: {activeValue.number_format}</small>}
      {activeMerge && activeAnchor !== activeCell && <small>Ô {activeCell} thuộc vùng gộp {activeMerge}. Giá trị được lưu tại {activeAnchor}.</small>}
      {activeMerge && !activeValue && <button className="rd-button" type="button" onClick={() => loadRange(sheet, rangeAround(activeAnchor))}>Xem ô gốc {activeAnchor}</button>}
      {activeValue?.value_status === "missing_cache" && <small>Ô công thức chưa có kết quả đã lưu; SourceLens không tự chạy lại công thức Excel.</small>}
    </aside>}
  </div>;
}

export function SourceViewer(props) {
  if (props.report?.source_format === "docx") return <WordOriginalViewer key={`${props.memory?.scope}:${props.report.sessionId}:${props.report.id}:${props.report.version_id ?? ""}`} {...props} />;
  return <IndexedSourceViewer {...props} />;
}

export function IndexedSourceViewer({ report, memory = null, focus, onFocus, onClearFocus, processing }) {
  const format = report?.source_format ?? "pdf";
  const [source, setSource] = useState(null);
  const [loading, setLoading] = useState(false);
  const [moreLoading, setMoreLoading] = useState(false);
  const [moreError, setMoreError] = useState("");
  const [accessLost, setAccessLost] = useState(false);
  const moreController = useRef(null);
  const [error, setError] = useState("");
  const [refreshNonce, setRefreshNonce] = useState(0);
  const base = API_PATH(report);
  const cacheScope = sourceCacheScope(report);
  const savedTextView = useMemo(() => {
    const value = memory?.read().nativeText;
    return value?.representation === cacheScope && typeof value.anchorId === "string" && Number.isInteger(value.sourceOffset) && value.sourceOffset >= 0 ? value : null;
  }, [memory, cacheScope, refreshNonce]);
  const sourceRequestSeq = useRef(0);
  const sourceController = useRef(null);
  const currentDocument = useRef({ sessionId: report?.sessionId, documentId: report?.id });
  currentDocument.current = { sessionId: report?.sessionId, documentId: report?.id };
  const [identityEpoch, setIdentityEpoch] = useState(0);

  useEffect(() => {
    const seenIdentityEvents = new Set();
    const clearForIdentityChange = (event) => {
      const nonce = event.detail?.nonce;
      if (nonce && seenIdentityEvents.has(nonce)) return;
      if (nonce) {
        seenIdentityEvents.add(nonce);
        if (seenIdentityEvents.size > 16) seenIdentityEvents.delete(seenIdentityEvents.values().next().value);
      }
      SOURCE_PAGE_CACHE.clear();
      sourceEpoch += 1;
      sourceController.current?.abort(); moreController.current?.abort(); moreController.current = null;
      sourceRequestSeq.current += 1;
      setSource(null);
      setError(event.detail?.reload === false ? "Phiên đăng nhập đã hết hạn. Đăng nhập lại để mở tài liệu này." : "");
      if (event.detail?.reload !== false) setIdentityEpoch((value) => value + 1);
    };
    const onDocumentDeleted = (event) => {
      const sessionId = event.detail?.sessionId;
      const documentId = event.detail?.documentId;
      clearCachedDocumentPages(sessionId, documentId);
      if (currentDocument.current.sessionId === sessionId && currentDocument.current.documentId === documentId) {
        sourceController.current?.abort(); moreController.current?.abort(); moreController.current = null;
        sourceRequestSeq.current += 1;
        setSource(null);
        setError("Tài liệu này đã bị xóa.");
      }
    };
    window.addEventListener("sourcelens:identity-changed", clearForIdentityChange);
    let channel = null;
    if ("BroadcastChannel" in window) {
      try { channel = new BroadcastChannel("sourcelens-session-events"); } catch { /* optional cross-tab invalidation */ }
    }
    if (channel) channel.onmessage = (event) => {
      if (event.data?.type === "identity") clearForIdentityChange({ detail: event.data });
      if (event.data?.type === "document-deleted") onDocumentDeleted({ detail: event.data });
    };
    window.addEventListener("sourcelens:document-deleted", onDocumentDeleted);
    return () => {
      window.removeEventListener("sourcelens:identity-changed", clearForIdentityChange);
      window.removeEventListener("sourcelens:document-deleted", onDocumentDeleted);
      channel?.close();
    };
  }, []);

  const denySource = useCallback(() => {
    sourceEpoch += 1;
    sourceController.current?.abort(); moreController.current?.abort(); moreController.current = null;
    sourceRequestSeq.current += 1;
    clearCachedDocumentPages(report?.sessionId, report?.id);
    queryClient.removeQueries({ queryKey: ["source-range", cacheScope] });
    setSource(null); setAccessLost(true); setError("SOURCE_ACCESS_LOST"); setLoading(false); setMoreLoading(false); setMoreError("");
  }, [report?.sessionId, report?.id, cacheScope]);

  const loadSource = useCallback(async () => {
    sourceController.current?.abort(); moreController.current?.abort(); moreController.current = null;
    const controller = new AbortController();
    sourceController.current = controller;
    const seq = ++sourceRequestSeq.current;
    setLoading(true); setError(""); setAccessLost(false);
    setMoreLoading(false); setMoreError("");
    try {
      const result = await fetchSourcePage(base, cacheScope, 0, SOURCE_PAGE_LIMIT, controller.signal);
      let page = sourcePageWithOffsets(result, 0);
      if (savedTextView && savedTextView.sourceOffset >= SOURCE_PAGE_LIMIT) {
        const offset = Math.max(0, savedTextView.sourceOffset - Math.floor(SOURCE_PAGE_LIMIT / 3));
        try {
          const resumed = await fetchSourcePage(base, cacheScope, offset, SOURCE_PAGE_LIMIT, controller.signal);
          page = mergeSourcePage(page, sourcePageWithOffsets(resumed, offset));
        } catch { /* A failed resume still leaves the first page readable, with an explicit position notice. */ }
      }
      if (seq === sourceRequestSeq.current) setSource((current) => {
        const next = { ...page, _viewScope: cacheScope };
        return current?._viewScope === cacheScope
          ? mergeSourcePage({ ...current, ...next, source_regions: current.source_regions, next_offset: current.next_offset }, next)
          : next;
      });
    } catch (reason) {
      if (seq === sourceRequestSeq.current) {
        if (accessLostError(reason)) denySource();
        else setError(reason.message || "Không mở được phần nội dung tài liệu.");
      }
    } finally {
      if (seq === sourceRequestSeq.current) setLoading(false);
    }
  }, [base, cacheScope, savedTextView, denySource]);

  const refreshSource = useCallback(() => {
    clearCachedDocumentPages(report?.sessionId, report?.id);
    queryClient.removeQueries({ queryKey: ["source-range", cacheScope] });
    sourceController.current?.abort(); moreController.current?.abort(); moreController.current = null; sourceRequestSeq.current += 1;
    setLoading(true); setError(""); setMoreError(""); setRefreshNonce((value) => value + 1);
  }, [report?.sessionId, report?.id, cacheScope]);

  useEffect(() => {
    setSource((current) => current?._viewScope === cacheScope ? current : null);
    if (report?.extraction_status === "ready") loadSource();
    return () => { sourceController.current?.abort(); moreController.current?.abort(); moreController.current = null; sourceRequestSeq.current += 1; };
  }, [report?.id, report?.extraction_status, loadSource, identityEpoch, refreshNonce]);

  const loadMore = useCallback(async () => {
    if (source?.next_offset == null || moreController.current || loading) return;
    const controller = new AbortController(); moreController.current = controller;
    const seq = sourceRequestSeq.current;
    setMoreLoading(true); setMoreError("");
    try {
      const offset = source.next_offset;
      const next = await fetchSourcePage(base, cacheScope, offset, SOURCE_PAGE_LIMIT, controller.signal);
      if (seq === sourceRequestSeq.current && !controller.signal.aborted) {
        setSource((current) => mergeSourcePage(current, sourcePageWithOffsets(next, offset), { advance: true }));
      }
    } catch (reason) {
      if (seq === sourceRequestSeq.current && !controller.signal.aborted) {
        if (accessLostError(reason)) denySource();
        else setMoreError("SOURCE_PAGE_UNAVAILABLE");
      }
    } finally {
      if (moreController.current === controller) {
        moreController.current = null;
        if (seq === sourceRequestSeq.current) setMoreLoading(false);
      }
    }
  }, [base, cacheScope, source?.next_offset, loading, denySource]);
  const visibleSource = source?._viewScope === cacheScope ? source : null;
  const readCitationPage = useCallback(async (offset, limit, signal, force) =>
    sourcePageWithOffsets(await fetchSourcePage(base, cacheScope, offset, limit, signal, force), offset), [base, cacheScope]);
  const mergeCitationPages = useCallback((pages) => {
    setSource((current) => current?._viewScope === cacheScope
      ? pages.reduce((merged, page) => mergeSourcePage(merged, page), current) : current);
  }, [cacheScope]);
  const citation = useNativeCitation({ base, scope: `${memory?.scope}:${cacheScope}:${identityEpoch}`,
    source: ["markdown", "docx"].includes(format) ? visibleSource : null, focus,
    readPage: readCitationPage, onPages: mergeCitationPages, onAccessLost: denySource, pageSize: SOURCE_PAGE_LIMIT });

  if (report?.extraction_status !== "ready") {
    const failed = report?.extraction_status === "failed";
    return <div className="rd-native">
      <SourceToolbar report={report} subtitle={FORMAT_LABEL[format] ?? "Tài liệu"} />
      <div className="rd-native-state" role={failed ? "alert" : "status"} aria-live={failed ? "assertive" : "polite"}>
        <span className={processing ? "rd-spinner" : ""} aria-hidden="true" />
        <b>{failed ? "Chưa thể mở nội dung tài liệu" : "Đang chuẩn bị tài liệu"}</b>
        <span>{failed ? "Bạn có thể thử đọc lại trong bảng trợ lý tài liệu." : "Bạn có thể soạn câu hỏi trước; hãy gửi khi tài liệu sẵn sàng để câu trả lời có nguồn chính xác."}</span>
      </div>
    </div>;
  }

  if (format === "pdf") return <PdfStage memory={memory} report={report} focus={focus} onClearFocus={onClearFocus} processing={processing} markedPages={new Set()} evidences={[]} />;
  if (format === "xlsx") return <WorkbookViewer key={`${memory?.scope}:${cacheScope}`} memory={memory} report={report} source={visibleSource} focus={focus} onFocus={onFocus} onClearFocus={onClearFocus} loadingSource={loading} sourceError={error} retrySource={refreshSource} accessLost={accessLost} onAccessLost={denySource} />;
  if (format === "markdown" || format === "docx") return <NativeTextViewer key={`${memory?.scope}:${cacheScope}`} memory={memory} initialView={savedTextView} report={report} source={visibleSource} focus={focus} onFocus={onFocus} onClearFocus={onClearFocus} loading={loading} error={error} retry={refreshSource} onMore={loadMore} moreLoading={moreLoading} moreError={moreError} accessLost={accessLost} citation={citation} />;
  return <div className="rd-native"><SourceToolbar report={report} subtitle="Định dạng chưa được hỗ trợ" /><div className="rd-native-state" role="status"><b>Chưa có trình xem cho định dạng này</b><span>Hãy tải xuống tệp gốc hoặc chọn tài liệu PDF, Markdown, Word hay Excel.</span></div></div>;
}
