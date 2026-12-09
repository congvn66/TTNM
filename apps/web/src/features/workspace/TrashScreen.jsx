import { useEffect, useRef, useState } from "react";
import { Icon } from "../reader/Icon.jsx";
import { useReports } from "../reader/useReports.js";
import { useDialogFocus } from "../../shared/hooks/useDialogFocus.js";
import { WorkspaceShell } from "./WorkspaceShell.jsx";
import { useTrash } from "./useTrash.js";
import "./trash.css";

const KINDS = { project: "Dự án", session: "Cuộc trò chuyện", document: "Tài liệu", folder: "Thư mục" };
const ICONS = { project: "folder", session: "message", document: "file", folder: "folder" };
const dateFormat = new Intl.DateTimeFormat("vi-VN", { day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit" });
function deletedTime(value) { const date = new Date(value); return Number.isNaN(date.getTime()) ? "Không rõ thời điểm" : dateFormat.format(date); }
function childSummary(item) {
  if (item.resource_kind === "project") return `${item.counts.documents ?? 0} tài liệu · ${item.counts.chats ?? 0} cuộc trò chuyện`;
  if (item.resource_kind === "folder" && item.counts.folders > 1) return `Gồm ${item.counts.folders - 1} thư mục con`;
  return "";
}

function RestoreNameDialog({ item, onSave, onClose }) {
  const [name, setName] = useState(item.display_name);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const panel = useDialogFocus(true, { onClose, busy });
  const submit = async (event) => {
    event.preventDefault();
    if (busy) return;
    if (!name.trim()) { setError("Nhập tên để khôi phục."); return; }
    setBusy(true); setError("");
    try { await onSave(name.trim()); onClose(); }
    catch (failure) { setError(failure.message || "Chưa khôi phục được. Hãy thử tên khác."); }
    finally { setBusy(false); }
  };
  return <div className="rd-modal-back" onMouseDown={(event) => { if (event.target === event.currentTarget && !busy) onClose(); }}>
    <form ref={panel} className="rd-modal" role="dialog" aria-modal="true" aria-labelledby="restore-title" aria-describedby="restore-hint" onSubmit={submit} aria-busy={busy}>
      <div className="rd-dialog-symbol"><Icon name="restore" size={23} /></div>
      <h2 id="restore-title">Đổi tên và khôi phục</h2>
      <p id="restore-hint" className="rd-small">Đã có {KINDS[item.resource_kind].toLowerCase()} trùng tên. Chọn tên khác để giữ cả hai mục.</p>
      <label className="rd-field">Tên {KINDS[item.resource_kind].toLowerCase()}<input className="ws-input" value={name} maxLength={120} disabled={busy} aria-invalid={Boolean(error)} aria-describedby={error ? "restore-error" : undefined} onChange={(event) => { setName(event.target.value); setError(""); }} /></label>
      {error && <p id="restore-error" role="alert" className="rd-error-text">{error}</p>}
      <div className="rd-modal-actions"><button type="button" className="rd-button" disabled={busy} onClick={onClose}>Hủy</button><button type="submit" className="rd-button primary" disabled={busy}>{busy ? "Đang khôi phục…" : "Khôi phục"}</button></div>
    </form>
  </div>;
}

export default function TrashScreen({ user, onNavigate, onSignOut }) {
  const reports = useReports({ user, syncUrl: false });
  const [draft, setDraft] = useState("");
  const [query, setQuery] = useState("");
  const [kind, setKind] = useState("all");
  const [renaming, setRenaming] = useState(null);
  const [notice, setNotice] = useState(null);
  const [rowErrors, setRowErrors] = useState({});
  const owner = useRef(user.id); owner.current = user.id;
  const trash = useTrash(user.id, { kind, query });
  useEffect(() => { const timer = setTimeout(() => setQuery(draft.trim()), 250); return () => clearTimeout(timer); }, [draft]);
  useEffect(() => { setRenaming(null); setNotice(null); setRowErrors({}); setDraft(""); setQuery(""); setKind("all"); }, [user.id]);
  const restored = (item, result, name) => {
    if (!result) return;
    setNotice({ text: `Đã khôi phục ${name || item.display_name}.`, result });
    setRowErrors((current) => { const next = { ...current }; delete next[item.operation_id]; return next; });
  };
  const restore = async (item, name) => {
    const captured = user.id;
    try { const result = await trash.restore(item, name); if (owner.current === captured) restored(item, result, name); return result; }
    catch (error) {
      if (owner.current !== captured) return null;
      if (["PROJECT_NAME_CONFLICT", "FOLDER_NAME_CONFLICT"].includes(error.code) && name === undefined) { setRenaming(item); return null; }
      if (name !== undefined) throw error;
      setRowErrors((current) => ({ ...current, [item.operation_id]: error.message || "Chưa khôi phục được. Hãy thử lại." }));
      if (error.code === "ARCHIVE_PARENT_REQUIRED") trash.reload();
      return null;
    }
  };
  const openRestored = (result) => {
    if (result.resource_kind === "document") { reports.select(result.resource_id); onNavigate?.(`/?r=${encodeURIComponent(result.resource_id)}`); }
    else onNavigate?.("/");
  };
  const hasFilters = Boolean(query || kind !== "all");
  return <WorkspaceShell page="trash" title="Thùng rác" reports={reports} user={user} onNavigate={onNavigate} onSignOut={onSignOut}>
    <div className="ws-page tr-page">
      <section className="tr-heading"><span className="tr-heading-icon"><Icon name="trash" size={24} /></span><div><p className="tr-eyebrow">QUẢN LÝ TÀI LIỆU</p><h2>Khôi phục những gì bạn cần</h2><p>Các mục đã xóa được giữ ở đây. Khôi phục để tiếp tục làm việc với tài liệu và lịch sử của bạn.</p></div></section>
      {notice && <div className="tr-success" role="status"><Icon name="check" size={18} /><span>{notice.text}</span><button type="button" className="rd-link" onClick={() => openRestored(notice.result)}>{notice.result.resource_kind === "document" ? "Mở tài liệu" : "Về tài liệu"}</button><button type="button" className="rd-icon-button" aria-label="Đóng thông báo" onClick={() => setNotice(null)}><Icon name="close" size={16} /></button></div>}
      <section className="tr-content" aria-label="Các mục đã xóa">
        <div className="tr-toolbar"><label className="tr-search"><Icon name="search" size={18} /><input aria-label="Tìm trong thùng rác" placeholder="Tìm mục đã xóa…" value={draft} onChange={(event) => setDraft(event.target.value)} /></label>
          <label className="tr-kind"><span>Loại mục</span><select className="ws-input" value={kind} onChange={(event) => setKind(event.target.value)}><option value="all">Tất cả</option>{Object.entries(KINDS).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>
          <button type="button" className="rd-icon-button" onClick={trash.reload} disabled={trash.loading} aria-label="Tải lại thùng rác" title="Tải lại"><Icon name="refresh" /></button>
        </div>
        {trash.error && <div className="ws-notice" role="alert"><span>{trash.error}</span><button type="button" className="rd-button" onClick={trash.reload}>Thử lại</button></div>}
        {trash.loading && !trash.items.length ? <div className="ws-state" role="status"><span className="rd-spinner" />Đang tải các mục đã xóa…</div> : !trash.items.length && !trash.error ? <div className="tr-empty"><span><Icon name={hasFilters ? "search" : "trash"} size={30} /></span><h3>{trash.cursor ? "Đã khôi phục các mục trên trang này" : hasFilters ? "Không tìm thấy mục phù hợp" : "Thùng rác đang trống"}</h3><p>{hasFilters ? "Thử tên khác hoặc xem tất cả loại mục." : "Khi xóa một tài liệu, thư mục hoặc dự án, bạn có thể tìm và khôi phục tại đây."}</p>{hasFilters && <button type="button" className="rd-button" onClick={() => { setDraft(""); setQuery(""); setKind("all"); }}>Xóa bộ lọc</button>}</div> : trash.items.length > 0 && <>
          <table className="tr-table" aria-label="Danh sách khôi phục" aria-busy={trash.loading}><thead><tr><th scope="col">Tên</th><th scope="col">Loại</th><th scope="col">Đã xóa</th><th scope="col"><span className="tr-sr">Thao tác</span></th></tr></thead><tbody>{trash.items.map((item) => <tr key={item.operation_id}>
            <td><div className="tr-name"><span className="tr-item-icon"><Icon name={ICONS[item.resource_kind]} size={20} /></span><div><strong title={item.display_name}>{item.display_name}</strong>{childSummary(item) && <small>{childSummary(item)}</small>}{item.blocked_by && <small className="tr-blocked">Khôi phục {KINDS[item.blocked_by.kind].toLowerCase()} chứa mục này trước.</small>}{rowErrors[item.operation_id] && <small role="alert" className="tr-row-error">{rowErrors[item.operation_id]}</small>}</div></div></td>
            <td data-label="Loại"><span className="tr-type">{KINDS[item.resource_kind]}</span></td><td data-label="Đã xóa"><time dateTime={item.archived_at}>{deletedTime(item.archived_at)}</time></td>
            <td className="tr-row-actions">{item.blocked_by ? <button type="button" className="rd-button" onClick={() => { setDraft(""); setQuery(""); setKind(item.blocked_by.kind); }}>Tìm {KINDS[item.blocked_by.kind].toLowerCase()}</button> : <button type="button" className="rd-button" aria-label={`Khôi phục ${item.display_name}`} disabled={trash.busy.includes(item.operation_id)} onClick={() => restore(item)}>{trash.busy.includes(item.operation_id) ? <span className="rd-spinner small" /> : <Icon name="restore" size={16} />}{trash.busy.includes(item.operation_id) ? "Đang khôi phục…" : "Khôi phục"}</button>}</td>
          </tr>)}</tbody></table>
        </>}
        {trash.cursor && <div className="tr-pagination"><button type="button" className="rd-button" onClick={trash.more} disabled={trash.loading}>{trash.loading ? "Đang tải…" : "Xem thêm"}</button></div>}
      </section>
      <p className="tr-footnote"><Icon name="restore" size={16} />Khôi phục dự án sẽ khôi phục cả các mục được xóa cùng lần đó. Những câu trả lời đã dừng sẽ không tự gửi lại.</p>
    </div>
    {renaming && <RestoreNameDialog key={renaming.operation_id} item={renaming} onClose={() => setRenaming(null)} onSave={(name) => restore(renaming, name)} />}
  </WorkspaceShell>;
}
