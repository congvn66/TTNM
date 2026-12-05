import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { request } from "../../shared/api/client.js";
import { PdfStage } from "./PdfStage.jsx";
import { Icon } from "./Icon.jsx";
import { queryCache, queryClient } from "../../shared/api/queryCache.js";

const FORMAT_LABEL = { pdf: "PDF", markdown: "Markdown", docx: "Word", xlsx: "Excel" };
const API_PATH = (report) => `/api/v1/sessions/${encodeURIComponent(report.sessionId)}/documents/${encodeURIComponent(report.id)}`;
const SOURCE_PAGE_LIMIT = 40;
const SOURCE_PAGE_CACHE_MAX = 12;
const SOURCE_PAGE_CACHE_TTL_MS = 3 * 60 * 1000;
const SOURCE_PAGE_CACHE = new Map();
let sourceEpoch = 0;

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

async function fetchSourcePage(base, scope, offset, limit, signal) {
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
  const match = String(address ?? "").replaceAll("$", "").match(/^([A-Z]+)(\d+)$/i);
  return match ? { col: columnNumber(match[1]), row: Number(match[2]) } : null;
}

function rangeAround(address) {
  const point = cellPosition(address);
  if (!point) return "A1:P32";
  const startCol = Math.max(1, point.col - 3);
  const endCol = startCol + 7;
  const startRow = Math.max(1, point.row - 4);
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
        cells.push(<Cell key={region.id} scope={header ? "col" : undefined} rowSpan={rowSpan} colSpan={colSpan} data-source-region={region.id} className={activeId === region.id ? "focused" : ""}>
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
  return a && b ? { first, row: a.row, col: a.col, rowSpan: b.row - a.row + 1, colSpan: b.col - a.col + 1 } : null;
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

function NativeTextViewer({ report, source, focus, onFocus, onClearFocus, loading, error, retry, onMore, moreLoading }) {
  const scrollRef = useRef(null);
  const blocks = useMemo(() => nativeBlocks(source?.source_regions), [source?.source_regions]);
  const [focusedRegion, setFocusedRegion] = useState(null);
  const base = API_PATH(report);

  useEffect(() => {
    const regionId = focus?.source_region_id;
    if (!regionId) { setFocusedRegion(null); return; }
    const visible = source?.source_regions?.find((item) => item.id === regionId);
    if (visible) { setFocusedRegion(visible); return; }
    let active = true;
    request(`${base}/source-regions/${encodeURIComponent(regionId)}`)
      .then((region) => { if (active) setFocusedRegion(region); })
      .catch(() => { if (active) setFocusedRegion(null); });
    return () => { active = false; };
  }, [focus?.source_region_id, source?.source_regions, base]);

  useEffect(() => {
    const id = focus?.source_region_id;
    if (!id) return;
    const frame = window.requestAnimationFrame(() => scrollRef.current?.querySelector(`[data-source-region="${CSS.escape(id)}"]`)?.scrollIntoView({ block: "center", behavior: "smooth" }));
    return () => window.cancelAnimationFrame(frame);
  }, [focus?.nonce, focus?.source_region_id, focusedRegion, blocks]);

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
      <button className="rd-button" type="button" onClick={retry} disabled={loading}><Icon name="refresh" size={16} /> Làm mới</button>
    </SourceToolbar>
    <div className="rd-native-scroll" ref={scrollRef}>
      {loading && !source && <div className="rd-native-state"><span className="rd-spinner" /> Đang mở tài liệu…</div>}
      {error && <div className="rd-native-state error" role="alert"><b>Không mở được tài liệu</b><span>{error}</span><button className="rd-button" onClick={retry}>Thử lại</button></div>}
      {!loading && !error && source && <article className={`rd-native-paper ${report.source_format}`}>
        <div className="rd-native-paper-head"><span>{FORMAT_LABEL[report.source_format]}</span><h1>{report.file_name}</h1></div>
        {focusedRegion && !source.source_regions?.some((item) => item.id === focusedRegion.id) && <section className="rd-native-citation-focus" aria-live="polite">
          <small>CĂN CỨ ĐƯỢC TRÍCH · {locationLabel(focusedRegion)}</small><p>{focusedRegion.text}</p>
        </section>}
        {blocks.map((block) => block.type === "gap" ? <div className="rd-native-gap" key={block.key} role="note">Đã lược qua {block.count} đoạn nguồn chưa tải. Dùng “Tải thêm nội dung” để tiếp tục đọc theo thứ tự.</div>
          : block.type === "table" ? <section className="rd-native-table-wrap" key={block.key}>
          <h2>{block.title}</h2>{renderNativeTable(block, focus?.source_region_id, choose)}
        </section> : <section key={block.key} data-source-region={block.region.id} className={`rd-native-region kind-${block.region.kind}${focus?.source_region_id === block.region.id ? " focused" : ""}`}>
        {block.region.kind === "heading" ? <h2><button type="button" className="rd-native-heading" onClick={() => choose(block.region)}>{block.region.text}</button></h2>
            : <button type="button" className="rd-native-region-content" onClick={() => choose(block.region)}><small>{locationLabel(block.region)}</small><span>{block.region.kind === "code" ? block.region.text : <SourceInline text={block.region.text} />}</span></button>}
        </section>)}
        {blocks.length === 0 && <p className="rd-native-empty">Tài liệu chưa có nội dung văn bản có thể hiển thị.</p>}
        {source.next_offset != null && <div className="rd-native-more"><button className="rd-button" type="button" onClick={onMore} disabled={moreLoading}>{moreLoading ? "Đang tải…" : "Tải thêm nội dung"}</button></div>}
      </article>}
    </div>
  </div>;
}

function WorkbookViewer({ report, source, focus, onFocus, onClearFocus, loadingSource, sourceError, retrySource }) {
  const base = API_PATH(report);
  const sheets = source?.manifest?.sheets ?? [];
  const [sheet, setSheet] = useState("");
  const [range, setRange] = useState("A1:P32");
  const [rangeInput, setRangeInput] = useState("A1:P32");
  const [windowData, setWindowData] = useState(null);
  const [loadingRange, setLoadingRange] = useState(false);
  const [rangeError, setRangeError] = useState("");
  const [activeCell, setActiveCell] = useState("");
  const requestSeq = useRef(0);
  const rangeController = useRef(null);
  const pendingFocusRange = useRef(null);
  const visibleSheets = sheets.filter((item) => item.state === "visible");
  const focusedHiddenSheet = sheets.find((item) => item.name === sheet && item.state !== "visible");

  useEffect(() => {
    const first = sheets.find((item) => item.state === "visible");
    if (first && !sheets.some((item) => item.name === sheet)) setSheet(first.name);
  }, [sheets, sheet]);

  useEffect(() => {
    if (source) return;
    setWindowData(null);
    setRangeError("");
    setActiveCell("");
  }, [source]);

  const loadRange = useCallback(async (sheetName = sheet, cellRange = range) => {
    if (!sheetName) return;
    rangeController.current?.abort();
    const controller = new AbortController();
    rangeController.current = controller;
    const seq = ++requestSeq.current;
    setLoadingRange(true); setRangeError("");
    try {
      const query = new URLSearchParams({ cell_range: cellRange });
      const result = await queryCache(["source-range", sourceCacheScope(report), sheetName, cellRange],
        (signal) => request(`${base}/sheets/${encodeURIComponent(sheetName)}/range?${query}`, { signal }),
        { staleTime: 60_000, gcTime: 180_000 });
      if (controller.signal.aborted) return;
      if (seq === requestSeq.current) { setWindowData(result); setRange(cellRange); setRangeInput(cellRange); }
    } catch (reason) {
      if (!controller.signal.aborted && seq === requestSeq.current) setRangeError(reason.message || "Không đọc được vùng ô này.");
    } finally { if (seq === requestSeq.current) setLoadingRange(false); }
  }, [base, sheet, range]);

  useEffect(() => () => {
    requestSeq.current += 1;
    rangeController.current?.abort();
  }, []);

  useEffect(() => {
    if (!sheet || !source) return;
    const targetRange = pendingFocusRange.current;
    pendingFocusRange.current = null;
    loadRange(sheet, targetRange ?? range);
  }, [sheet, Boolean(source)]);

  useEffect(() => {
    const origin = (focus?.origins ?? []).find((item) => item.type === "xlsx_cell" || item.type === "xlsx_range");
    if (!origin?.sheet_name) return;
    const address = origin.cell ?? origin.range?.split(":")[0];
    setSheet(origin.sheet_name);
    setActiveCell(address ?? "");
    const targetRange = rangeAround(address);
    if (origin.sheet_name !== sheet) pendingFocusRange.current = targetRange;
    else if (!cellContains(range, address)) loadRange(origin.sheet_name, targetRange);
  }, [focus?.nonce, focus?.source_region_id]);

  useEffect(() => {
    if (activeCell && !loadingRange) window.requestAnimationFrame(() => document.querySelector(`[data-xlsx-cell="${CSS.escape(activeCell)}"]`)?.scrollIntoView({ block: "center", inline: "center", behavior: "smooth" }));
  }, [activeCell, windowData, loadingRange]);

  const cells = windowData?.cells ?? [];
  const gridColumns = windowData?.range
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
  const mergeMap = useMemo(() => {
    const starts = new Map();
    const covered = new Set();
    for (const ref of windowData?.merged_ranges ?? []) {
      const bounds = mergeBounds(ref);
      if (!bounds) continue;
      if (cellContains(range, bounds.first)) starts.set(bounds.first, bounds);
      for (let row = bounds.row; row < bounds.row + bounds.rowSpan; row += 1) {
        for (let col = bounds.col; col < bounds.col + bounds.colSpan; col += 1) {
          const address = `${columnName(col)}${row}`;
          if (address !== bounds.first && cellContains(range, address)) covered.add(address);
        }
      }
    }
    return { starts, covered };
  }, [windowData?.merged_ranges, range]);

  const chooseCell = (cell) => {
    const origin = cell.origins?.[0] ?? {};
    setActiveCell(origin.cell ?? "");
    onFocus({ source_region_id: cell.id, origins: cell.origins ?? [], selector: cell.selector, label: `${origin.sheet_name}!${origin.cell}`, value: cell.value, formula: cell.formula, key: cell.id });
  };

  return <div className="rd-native rd-native-xlsx">
    <SourceToolbar report={report} subtitle={`${sheets.length} trang tính · Chọn vùng cần xem`}>
      {focus?.source_region_id && <button className="rd-button" type="button" onClick={onClearFocus}>Bỏ chọn ô</button>}
      <button className="rd-button" type="button" onClick={retrySource} disabled={loadingSource}><Icon name="refresh" size={16} /> Làm mới</button>
    </SourceToolbar>
    <div className="rd-xlsx-toolbar">
      <label>Trang tính<select value={sheet} onChange={(event) => { setWindowData(null); setSheet(event.target.value); setActiveCell(""); onClearFocus(); }} disabled={!visibleSheets.length}>
        {focusedHiddenSheet && <option value={focusedHiddenSheet.name} disabled>{focusedHiddenSheet.name} · ẩn (đang mở từ trích dẫn)</option>}
        {visibleSheets.map((item) => <option key={item.name} value={item.name}>{item.name}</option>)}
      </select></label>
      <form onSubmit={(event) => { event.preventDefault(); setActiveCell(""); onClearFocus(); loadRange(sheet, rangeInput.trim().toUpperCase()); }}>
        <label htmlFor="rd-xlsx-range">Địa chỉ ô</label><input id="rd-xlsx-range" value={rangeInput} onChange={(event) => setRangeInput(event.target.value)} placeholder="A1:P32" />
        <button className="rd-button primary" disabled={loadingRange || !sheet}>Xem vùng</button>
      </form>
    </div>
    {loadingSource && !source && <div className="rd-native-loading" role="status"><span className="rd-spinner" /> Đang mở bảng tính…</div>}
    {sourceError && <div className="rd-native-state error" role="alert">{sourceError}<button className="rd-button" onClick={retrySource}>Thử lại</button></div>}
    {rangeError && <div className="rd-native-state error" role="alert">{rangeError}</div>}
    {loadingRange && <div className="rd-native-loading" role="status"><span className="rd-spinner" /> Đang mở vùng ô…</div>}
    <div className="rd-xlsx-sheet-tabs" role="tablist" aria-label="Các trang tính trong bảng tính">
      {visibleSheets.map((item) => <button key={item.name} type="button" role="tab" aria-selected={sheet === item.name} className={sheet === item.name ? "active" : ""} onClick={() => { if (sheet !== item.name) setWindowData(null); setSheet(item.name); setActiveCell(""); onClearFocus(); }}>{item.name}</button>)}
      {focusedHiddenSheet && <button key={focusedHiddenSheet.name} type="button" role="tab" aria-selected="true" className="active" disabled>{focusedHiddenSheet.name} · ẩn</button>}
    </div>
    {source && !visibleSheets.length && !focusedHiddenSheet && <div className="rd-native-state" role="status">Tài liệu không có trang tính đang hiển thị. Bạn có thể mở trang tính ẩn từ trích dẫn cụ thể trong câu trả lời.</div>}
    <div className="rd-xlsx-grid-wrap" aria-busy={loadingRange}>
      {rows.length > 0 && <table className="rd-xlsx-grid" aria-label={`Vùng ${windowData.sheet_name}!${windowData.cell_range}`}><thead><tr><th scope="col">#</th>{gridColumns.map((column) => <th key={column} scope="col">{columnName(column)}</th>)}</tr></thead><tbody>
        {rows.map(([rowNumber, rowCells]) => <tr key={rowNumber}><th scope="row">{rowNumber}</th>
          {rowCells.map(({ cell, row, col }) => {
            const address = cell.origins?.[0]?.cell;
            if (mergeMap.covered.has(address)) return null;
            const merge = mergeMap.starts.get(address);
            return <td key={address} data-xlsx-cell={address} className={`${activeCell === address || focus?.source_region_id === cell.id ? "focused" : ""}${cell.value_kind === "formula" ? " formula" : ""}`} rowSpan={merge?.rowSpan} colSpan={merge?.colSpan}>
              <button type="button" onClick={() => chooseCell(cell)} aria-label={`${address}: ${cell.formula ? `công thức ${cell.formula}, giá trị ${cell.value ?? "chưa có kết quả lưu"}` : cell.value ?? "ô trống"}`}>
                <small>{address}</small><span>{cell.value ?? ""}</span>
              </button>
            </td>;
          })}
        </tr>)}
      </tbody></table>}
      {!loadingRange && !rangeError && !rows.length && <div className="rd-native-empty">Chọn sheet và phạm vi để xem dữ liệu.</div>}
    </div>
    {activeCell && <aside className="rd-xlsx-cell-detail" aria-live="polite"><b>{sheet}!{activeCell}</b>
      {cells.find((cell) => cell.origins?.[0]?.cell === activeCell)?.formula && <code>{cells.find((cell) => cell.origins?.[0]?.cell === activeCell).formula}</code>}
      <span>{cells.find((cell) => cell.origins?.[0]?.cell === activeCell)?.value ?? "Ô không có giá trị được lưu."}</span>
      {cells.find((cell) => cell.origins?.[0]?.cell === activeCell)?.number_format && <small>Định dạng ô: {cells.find((cell) => cell.origins?.[0]?.cell === activeCell).number_format}</small>}
      {cells.find((cell) => cell.origins?.[0]?.cell === activeCell)?.value_status === "missing_cache" && <small>Ô công thức chưa có kết quả đã lưu; SourceLens không tự chạy lại công thức Excel.</small>}
    </aside>}
  </div>;
}

export function SourceViewer({ report, focus, onFocus, onClearFocus, processing }) {
  const format = report?.source_format ?? "pdf";
  const [source, setSource] = useState(null);
  const [loading, setLoading] = useState(false);
  const [moreLoading, setMoreLoading] = useState(false);
  const [error, setError] = useState("");
  const base = API_PATH(report);
  const cacheScope = sourceCacheScope(report);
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
      sourceController.current?.abort();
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
        sourceController.current?.abort();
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

  const loadSource = useCallback(async () => {
    sourceController.current?.abort();
    const controller = new AbortController();
    sourceController.current = controller;
    const seq = ++sourceRequestSeq.current;
    setLoading(true); setError("");
    setMoreLoading(false);
    try {
      const result = await fetchSourcePage(base, cacheScope, 0, SOURCE_PAGE_LIMIT, controller.signal);
      if (seq === sourceRequestSeq.current) setSource(sourcePageWithOffsets(result, 0));
    } catch (reason) {
      if (seq === sourceRequestSeq.current) setError(reason.message || "Không mở được phần nội dung tài liệu.");
    } finally {
      if (seq === sourceRequestSeq.current) setLoading(false);
    }
  }, [base, cacheScope]);

  const refreshSource = useCallback(() => {
    clearCachedDocumentPages(report?.sessionId, report?.id);
    queryClient.removeQueries({ queryKey: ["source-range", cacheScope] });
    setSource(null);
    return loadSource();
  }, [loadSource, report?.sessionId, report?.id, cacheScope]);

  useEffect(() => {
    setSource(null);
    if (report?.extraction_status === "ready") loadSource();
    return () => { sourceController.current?.abort(); sourceRequestSeq.current += 1; };
  }, [report?.id, report?.extraction_status, loadSource, identityEpoch]);

  // A citation may point beyond the first source page. Resolve its ordinal and
  // load that page so clicking a citation navigates to the source in context.
  useEffect(() => {
    const regionId = focus?.source_region_id;
    if (format === "xlsx" || !regionId || !source || source.source_regions?.some((item) => item.id === regionId)) return;
    let active = true;
    request(`${base}/source-regions/${encodeURIComponent(regionId)}`)
      .then(async (region) => {
        if (!active || !Number.isInteger(region.source_offset) || region.source_offset < 0) return;
        const offset = Math.max(0, region.source_offset - Math.floor(SOURCE_PAGE_LIMIT / 3));
        const page = await fetchSourcePage(base, cacheScope, offset, SOURCE_PAGE_LIMIT);
        if (!active) return;
        let windowPage = sourcePageWithOffsets(page, offset);
        if (!windowPage.source_regions.some((item) => item.id === regionId)) {
          const exact = await fetchSourcePage(base, cacheScope, region.source_offset, 1);
          if (!active) return;
          windowPage = mergeSourcePage(windowPage, sourcePageWithOffsets(exact, region.source_offset));
        }
        setSource((current) => mergeSourcePage(current, windowPage));
      })
      .catch(() => {});
    return () => { active = false; };
  }, [base, cacheScope, focus?.nonce, focus?.source_region_id, format, source]);

  const loadMore = useCallback(async () => {
    if (source?.next_offset == null) return;
    const seq = sourceRequestSeq.current;
    setMoreLoading(true);
    try {
      const offset = source.next_offset;
      const next = await fetchSourcePage(base, cacheScope, offset, SOURCE_PAGE_LIMIT);
      if (seq === sourceRequestSeq.current) {
        setSource((current) => mergeSourcePage(current, sourcePageWithOffsets(next, offset), { advance: true }));
      }
    } catch (reason) {
      if (seq === sourceRequestSeq.current) setError(reason.message || "Không tải thêm được nội dung.");
    } finally {
      if (seq === sourceRequestSeq.current) setMoreLoading(false);
    }
  }, [base, cacheScope, source?.next_offset]);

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

  if (format === "pdf") return <PdfStage report={report} focus={focus} onClearFocus={onClearFocus} processing={processing} markedPages={new Set()} evidences={[]} />;
  if (format === "xlsx") return <WorkbookViewer key={`${report?.sessionId}:${report?.id}`} report={report} source={source} focus={focus} onFocus={onFocus} onClearFocus={onClearFocus} loadingSource={loading} sourceError={error} retrySource={refreshSource} />;
  if (format === "markdown" || format === "docx") return <NativeTextViewer key={`${report?.sessionId}:${report?.id}`} report={report} source={source} focus={focus} onFocus={onFocus} onClearFocus={onClearFocus} loading={loading} error={error} retry={refreshSource} onMore={loadMore} moreLoading={moreLoading} />;
  return <div className="rd-native"><SourceToolbar report={report} subtitle="Định dạng chưa được hỗ trợ" /><div className="rd-native-state" role="status"><b>Chưa có trình xem cho định dạng này</b><span>Hãy tải xuống tệp gốc hoặc chọn tài liệu PDF, Markdown, Word hay Excel.</span></div></div>;
}
