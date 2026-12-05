import { useRef, useState } from "react";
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

export function Home({ onFile, onSample, uploading, project = "", account = null, onSignIn = null }) {
  return <main className="rd-home rd-landing" id="main-content">
    <section className="rd-hero">
      <p className="rd-eyebrow">SourceLens</p>
      <h1>Đọc tài liệu, hỏi đáp có căn cứ</h1>
      <p className="rd-hero-copy">Mở PDF, Markdown, Word hoặc Excel; đặt câu hỏi và xem trích dẫn ngay tại vị trí trong tài liệu.</p>
      <div className="rd-hero-actions">
        {!account && onSignIn && <button type="button" className="rd-button primary" onClick={() => onSignIn("register")}>Bắt đầu miễn phí</button>}
        <button type="button" className="rd-button" onClick={onSample} disabled={Boolean(uploading)}>Xem báo cáo mẫu</button>
      </div>
      <DropZone onFile={onFile} uploading={uploading} />
      {project && <p className="rd-small">Lưu vào {project}</p>}
    </section>
    <section className="rd-features" aria-label="Tính năng">
      <article className="rd-feature"><div className="rd-feature-icon"><Icon name="file" size={18} /></div><h2>Giữ cấu trúc gốc</h2><p>Xem PDF theo trang, Word theo đoạn và bảng, Excel theo sheet và ô.</p></article>
      <article className="rd-feature"><div className="rd-feature-icon"><Icon name="search" size={18} /></div><h2>Trích dẫn có vị trí</h2><p>Mỗi căn cứ giữ vị trí tương ứng trong tài liệu gốc.</p></article>
      <article className="rd-feature"><div className="rd-feature-icon"><Icon name="message" size={18} /></div><h2>Hỏi đáp nhanh</h2><p>Đặt câu hỏi về báo cáo và kiểm tra câu trả lời ngay trên bằng chứng.</p></article>
    </section>
  </main>;
}
