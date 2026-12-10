import { useEffect, useState } from "react";
import { useDialogFocus } from "../../shared/hooks/useDialogFocus.js";
import { Icon } from "./Icon.jsx";

export function folderOptions(folders = [], excludedId = null) {
  const excluded = new Set(excludedId ? [excludedId] : []);
  let changed = true;
  while (changed) {
    changed = false;
    for (const item of folders) if (excluded.has(item.parent_id) && !excluded.has(item.id)) { excluded.add(item.id); changed = true; }
  }
  const result = [], seen = new Set();
  const visit = (parentId, depth) => {
    for (const item of folders.filter((folder) => (folder.parent_id ?? null) === parentId)) {
      if (seen.has(item.id) || excluded.has(item.id)) continue;
      seen.add(item.id); result.push({ ...item, depth }); visit(item.id, depth + 1);
    }
  };
  visit(null, 0);
  return result;
}

export function FolderDialog({ project, folder = null, parent = null, folders = [], onSave, onClose }) {
  const [name, setName] = useState(folder?.name ?? "");
  const [parentId, setParentId] = useState(folder?.parent_id ?? parent?.id ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const panel = useDialogFocus(true, { onClose, busy });
  const submit = async (event) => {
    event.preventDefault();
    if (!name.trim()) { setError("Nhập tên thư mục."); return; }
    if (busy) return;
    setBusy(true); setError("");
    try { await onSave({ ...(folder ?? {}), name: name.trim(), parent_id: parentId || null }); onClose(); }
    catch (failure) { setError(failure.message || "Chưa lưu được thư mục. Hãy thử lại."); }
    finally { setBusy(false); }
  };
  return <div className="rd-modal-back" onMouseDown={(event) => { if (event.target === event.currentTarget && !busy) onClose(); }}>
    <form ref={panel} className="rd-modal rd-library-dialog" role="dialog" aria-modal="true" aria-labelledby="rd-folder-title" aria-describedby="rd-folder-context" aria-busy={busy} onSubmit={submit}>
      <div className="rd-dialog-symbol"><Icon name="folderPlus" size={23} /></div>
      <h2 id="rd-folder-title">{folder ? "Sửa thư mục" : "Tạo thư mục"}</h2>
      <p id="rd-folder-context" className="rd-small">Sắp xếp tài liệu trong {project.name}.</p>
      <label className="rd-field">Tên thư mục<input className="rd-input" value={name} maxLength={120} disabled={busy} aria-invalid={Boolean(error)} aria-describedby={error ? "rd-folder-error" : undefined} onChange={(event) => { setName(event.target.value); setError(""); }} placeholder="Ví dụ: Báo cáo quý 1" /></label>
      <label className="rd-field">Nằm trong<select className="rd-input" value={parentId} disabled={busy} onChange={(event) => setParentId(event.target.value)}><option value="">Gốc dự án</option>
        {folderOptions(folders, folder?.id).map((item) => <option value={item.id} key={item.id}>{`${"— ".repeat(item.depth)}${item.name}`}</option>)}
      </select></label>
      {error && <p id="rd-folder-error" className="rd-error-text" role="alert">{error}</p>}
      <div className="rd-modal-actions"><button type="button" className="rd-button" onClick={onClose} disabled={busy}>Hủy</button><button type="submit" className="rd-button primary" disabled={busy}>{busy ? <><span className="rd-spinner small" />Đang lưu…</> : folder ? "Lưu thay đổi" : "Tạo thư mục"}</button></div>
    </form>
  </div>;
}

export function DocumentFolderDialog({ report, project, loadFolders, onSave, onClose }) {
  const [folders, setFolders] = useState([]);
  const [folderId, setFolderId] = useState(report.folder_id ?? "");
  const [loading, setLoading] = useState(true);
  const [dataReady, setDataReady] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const panel = useDialogFocus(true, { onClose, busy });
  useEffect(() => {
    let active = true;
    setLoading(true); setDataReady(false); setError("");
    loadFolders(project, { force: attempt > 0 }).then((items) => { if (active) { setFolders(items); setDataReady(true); } })
      .catch((failure) => { if (active) setError(failure.message || "Chưa tải được thư mục."); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [project.id, loadFolders, attempt]);
  const submit = async (event) => {
    event.preventDefault();
    if (busy || loading || !dataReady) return;
    setBusy(true); setError("");
    try { await onSave(folderId || null); onClose(); }
    catch (failure) { setError(failure.message || "Chưa sắp xếp được tài liệu. Hãy thử lại."); }
    finally { setBusy(false); }
  };
  return <div className="rd-modal-back" onMouseDown={(event) => { if (event.target === event.currentTarget && !busy) onClose(); }}>
    <form ref={panel} className="rd-modal rd-library-dialog" role="dialog" aria-modal="true" aria-labelledby="rd-location-title" aria-describedby="rd-location-context" aria-busy={busy || loading} onSubmit={submit}>
      <div className="rd-dialog-symbol"><Icon name="folder" size={23} /></div><h2 id="rd-location-title">Chọn thư mục</h2>
      <p id="rd-location-context" className="rd-small"><b>{report.file_name}</b> · {project.name}</p>
      {loading ? <p className="rd-small" role="status"><span className="rd-spinner" /> Đang mở thư mục…</p> : <label className="rd-field">Vị trí lưu<select className="rd-input" value={folderId} onChange={(event) => setFolderId(event.target.value)} disabled={busy}><option value="">Gốc dự án</option>{folderOptions(folders).map((item) => <option key={item.id} value={item.id}>{`${"— ".repeat(item.depth)}${item.name}`}</option>)}</select></label>}
      <p className="rd-small">Nội dung tài liệu và cuộc trò chuyện được giữ nguyên.</p>
      {error && <div className="rd-error-text" role="alert">{error} <button type="button" className="rd-link" onClick={() => setAttempt((value) => value + 1)} disabled={busy}>Tải lại thư mục</button></div>}
      <div className="rd-modal-actions"><button type="button" className="rd-button" onClick={onClose} disabled={busy}>Hủy</button><button type="submit" className="rd-button primary" disabled={busy || loading || !dataReady}>{busy ? "Đang lưu…" : "Lưu vị trí"}</button></div>
    </form>
  </div>;
}
