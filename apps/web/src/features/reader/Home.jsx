import { useMemo, useRef, useState } from "react";
import { Icon } from "./Icon.jsx";

export const SAMPLE_URL = "/samples/bao-cao-mau-huong-lua.pdf";

// A ready report has no status text: its green dot says it.
function statusText(report) {
  return ({ queued: "Đang chờ", processing: "Đang đọc", ready: "", failed: "Không đọc được" }[report.extraction_status] ?? "Đang đọc");
}

/** "3 trang · Đang đọc · hôm nay 10:00", leaving out the parts a report does not have. */
export function reportMeta(report, { withDate = true } = {}) {
  return [report.page_count ? `${report.page_count} trang` : "", statusText(report), withDate ? when(report.created_at) : ""].filter(Boolean).join(" · ");
}

export function StatusDot({ report }) {
  return <span className={`rd-dot ${report.extraction_status}`} aria-hidden="true" />;
}

function when(value) {
  const time = Date.parse(value ?? "");
  if (!Number.isFinite(time)) return "";
  const date = new Date(time);
  const today = new Date().toDateString() === date.toDateString();
  const clock = date.toLocaleTimeString("vi-VN", { hour: "2-digit", minute: "2-digit" });
  return today ? `hôm nay ${clock}` : `${date.toLocaleDateString("vi-VN", { day: "numeric", month: "numeric" })} ${clock}`;
}

export function DropZone({ onFile, uploading, compact = false }) {
  const inputRef = useRef(null);
  const [over, setOver] = useState(false);
  const touch = typeof window !== "undefined" && Boolean(window.matchMedia?.("(pointer: coarse)").matches);
  return <div className={`rd-drop${over ? " over" : ""}${compact ? " compact" : ""}`}
    onDragOver={(event) => { event.preventDefault(); setOver(true); }}
    onDragLeave={() => setOver(false)}
    onDrop={(event) => { event.preventDefault(); setOver(false); onFile(event.dataTransfer.files?.[0]); }}>
    {uploading
      ? <div className="rd-drop-busy" role="status"><span className="rd-spinner large" aria-hidden="true" /><b>Đang tải lên {uploading.name}…</b></div>
      : <>
        <svg width="40" height="40" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true"><path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z" /><path d="M14 3v5h5" /><path d="M12 17v-6M9.5 13.5 12 11l2.5 2.5" /></svg>
        {/* A finger cannot drag a file: on touch the box only offers to pick one. */}
        <b>{touch ? "Chọn tài liệu" : "Kéo tài liệu vào đây"}</b>
        <button type="button" className="rd-button primary" onClick={() => inputRef.current?.click()}>Chọn tệp</button>
        <small>PDF, Markdown, Word hoặc Excel · tối đa 100 MiB</small>
      </>}
    <input ref={inputRef} type="file" accept=".pdf,.md,.markdown,.docx,.xlsx,application/pdf,text/markdown,application/vnd.openxmlformats-officedocument.wordprocessingml.document,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" hidden onChange={(event) => { onFile(event.target.files?.[0]); event.target.value = ""; }} />
  </div>;
}

export function documentFormat(report) {
  const type = report.source_format ?? String(report.file_name ?? "").split(".").at(-1)?.toLowerCase();
  return ({ pdf: "PDF", markdown: "MD", md: "MD", docx: "WORD", xlsx: "EXCEL" })[type] ?? "TỆP";
}

function RecentDocuments({ reports, onOpen }) {
  const [filter, setFilter] = useState("all");
  const [sort, setSort] = useState("recent");
  const [query, setQuery] = useState("");
  const shown = useMemo(() => reports.filter((report) => (filter === "all" || documentFormat(report) === filter)
    && report.file_name.toLocaleLowerCase("vi").includes(query.trim().toLocaleLowerCase("vi")))
    .sort((a, b) => sort === "name" ? a.file_name.localeCompare(b.file_name, "vi", { numeric: true }) : String(b.created_at ?? "").localeCompare(String(a.created_at ?? ""))), [reports, filter, sort, query]);
  return <section className="rd-recent" aria-labelledby="rd-recent-title">
    <div className="rd-section-heading"><div><p className="rd-eyebrow">Tiếp tục công việc</p><h2 id="rd-recent-title">Tài liệu của bạn <span>{reports.length}</span></h2></div>
      <label className="rd-sort">Sắp xếp<select value={sort} onChange={(event) => setSort(event.target.value)}><option value="recent">Mới nhất</option><option value="name">Tên A–Z</option></select></label>
    </div>
    <div className="rd-library-filters"><div className="rd-filter-pills" role="group" aria-label="Loại tài liệu">
      {[["all", "Tất cả"], ["PDF", "PDF"], ["WORD", "Word"], ["EXCEL", "Excel"], ["MD", "Markdown"]].map(([key, label]) => <button key={key} type="button" aria-pressed={filter === key} onClick={() => setFilter(key)}>{label}</button>)}
    </div><label className="rd-recent-search"><Icon name="search" size={16} /><input aria-label="Tìm trong tài liệu của bạn" placeholder="Tìm theo tên tài liệu" value={query} onChange={(event) => setQuery(event.target.value)} /></label></div>
    {shown.length ? <ul className="rd-recent-grid">{shown.map((report) => <li key={report.id}><button type="button" className="rd-document-card" onClick={() => onOpen(report.id)} aria-label={`Mở ${report.file_name}`}>
      <div className="rd-document-card-top"><span className={`rd-format-badge ${documentFormat(report).toLowerCase()}`}><Icon name="file" size={20} /><b>{documentFormat(report)}</b></span><Icon name="chevron" size={17} /></div>
      <strong title={report.file_name}>{report.file_name}</strong><span className="rd-document-meta"><StatusDot report={report} />{reportMeta(report) || "Sẵn sàng để mở"}</span>
    </button></li>)}</ul> : <div className="rd-filter-empty"><Icon name="search" size={25} /><h3>Không có tài liệu phù hợp</h3><p>Thử một tên khác hoặc xem tất cả định dạng.</p><button type="button" className="rd-button" onClick={() => { setFilter("all"); setQuery(""); }}>Xóa bộ lọc</button></div>}
  </section>;
}

export function Home({ onFile, onSample, uploading, project = "", account = null, onSignIn = null, reports = [], onOpen }) {
  const returning = Boolean(account && reports.length);
  return <main className={`rd-home rd-landing${returning ? " rd-home-returning" : ""}`} id="main-content">
    {returning ? <>
      <section className="rd-welcome"><div><p className="rd-eyebrow">Không gian làm việc</p><h1>Cùng khám phá tài liệu của bạn.</h1><p>Mở lại báo cáo gần đây hoặc thêm tài liệu để bắt đầu một góc nhìn mới.</p></div><button type="button" className="rd-button" onClick={onSample} disabled={Boolean(uploading)}><Icon name="eye" size={16} />Xem báo cáo mẫu</button></section>
      <DropZone onFile={onFile} uploading={uploading} compact />
      <RecentDocuments reports={reports} onOpen={onOpen} />
    </> : <>
      <section className="rd-hero">
        <p className="rd-eyebrow">Một nơi để đọc và hiểu</p>
        <h1>Đọc tài liệu, hỏi đáp có căn cứ</h1>
        <p className="rd-hero-copy">Từ một câu hỏi đến đúng đoạn văn, ô bảng hay biểu đồ. Giữ mọi kết luận gắn với tài liệu của bạn.</p>
        <div className="rd-hero-actions">
          {!account && onSignIn && <button type="button" className="rd-button primary" onClick={() => onSignIn("register")}>Tạo tài khoản</button>}
          <button type="button" className="rd-button" onClick={onSample} disabled={Boolean(uploading)}>Xem báo cáo mẫu</button>
        </div>
        <DropZone onFile={onFile} uploading={uploading} />
        {project && <p className="rd-small">Lưu vào {project}</p>}
      </section>
      <section className="rd-features" aria-label="Tính năng">
        <article className="rd-feature"><div className="rd-feature-icon"><Icon name="file" size={18} /></div><h2>Giữ cấu trúc gốc</h2><p>Xem PDF theo trang, Word theo đoạn và bảng, Excel theo trang tính và ô.</p></article>
        <article className="rd-feature"><div className="rd-feature-icon"><Icon name="search" size={18} /></div><h2>Đến đúng nguồn dẫn</h2><p>Chọn một trích dẫn để mở ngay vị trí làm căn cứ trong tài liệu.</p></article>
        <article className="rd-feature"><div className="rd-feature-icon"><Icon name="message" size={18} /></div><h2>Từ câu hỏi đến hiểu biết</h2><p>Đặt câu hỏi, kiểm tra số liệu và theo dõi cách tính trong cùng một không gian.</p></article>
      </section>
    </>}
  </main>;
}
