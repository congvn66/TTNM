import { useEffect, useRef, useState } from "react";
import { Icon } from "./Icon.jsx";
import { reportMeta, StatusDot } from "./Home.jsx";
import { matchesQuery } from "./search.js";
import { groupReports, isDefaultProject } from "./useProjects.js";

function useDismiss(open, close, refs) {
  useEffect(() => {
    if (!open) return undefined;
    const onPointer = (event) => { if (!refs.some((ref) => ref.current?.contains(event.target))) close(); };
    const onKey = (event) => { if (event.key === "Escape") close(); };
    document.addEventListener("pointerdown", onPointer);
    document.addEventListener("keydown", onKey);
    return () => { document.removeEventListener("pointerdown", onPointer); document.removeEventListener("keydown", onKey); };
  }, [open, close, refs]);
}

/**
 * A ⋯ menu. Inside the sidebar its panel is placed on the page (position: fixed), so the
 * scrolling report list does not clip it.
 */
function Menu({ items, label = "Tùy chọn báo cáo", className = "", floating = false }) {
  const [open, setOpen] = useState(false);
  const [place, setPlace] = useState(null);
  const buttonRef = useRef(null);
  const panelRef = useRef(null);
  useDismiss(open, () => setOpen(false), [buttonRef, panelRef]);
  // A floating panel is placed once, when it opens: close it when the list scrolls or the window
  // resizes, or it would stay put beside another row (and "Xóa" there would delete this one).
  useEffect(() => {
    if (!open || !floating) return undefined;
    const close = () => setOpen(false);
    window.addEventListener("scroll", close, true);
    window.addEventListener("resize", close);
    return () => { window.removeEventListener("scroll", close, true); window.removeEventListener("resize", close); };
  }, [open, floating]);
  const toggle = (event) => {
    event.stopPropagation();
    if (!open && floating) {
      const box = buttonRef.current.getBoundingClientRect();
      setPlace({ position: "fixed", top: Math.min(box.bottom + 4, window.innerHeight - 160), left: Math.max(8, Math.min(box.left, window.innerWidth - 200)), right: "auto" });
    }
    setOpen((value) => !value);
  };
  return <div className={`rd-menu ${className}`}>
    <button ref={buttonRef} type="button" className="rd-icon-button" aria-label={label} title={label} aria-expanded={open} aria-haspopup="menu" onClick={toggle}>
      <Icon name="more" size={floating ? 16 : 18} />
    </button>
    {open && <div ref={panelRef} className="rd-popover rd-menu-panel" role="menu" style={floating ? place : undefined}>
      {items.filter(Boolean).map((item) => <button key={item.label} type="button" role="menuitem" disabled={item.disabled} className={item.danger ? "danger" : ""} onClick={() => { setOpen(false); item.onClick(); }}>{item.label}</button>)}
    </div>}
  </div>;
}

const THEMES = [{ value: "system", icon: "monitor", label: "Tự động" }, { value: "light", icon: "sun", label: "Sáng" }, { value: "dark", icon: "moon", label: "Tối" }];

function AccountMenu({ user, onSettings, onSignOut }) {
  const [open, setOpen] = useState(false);
  const buttonRef = useRef(null);
  const panelRef = useRef(null);
  useDismiss(open, () => setOpen(false), [buttonRef, panelRef]);
  const name = user.display_name || user.email || "";
  return <div className="rd-account">
    <button ref={buttonRef} type="button" className="rd-side-item" aria-haspopup="menu" aria-expanded={open} onClick={() => setOpen((value) => !value)}>
      <span className="rd-avatar" aria-hidden="true">{name.trim().charAt(0).toUpperCase() || "?"}</span><span className="rd-side-label">{name}</span>
    </button>
    {open && <div ref={panelRef} className="rd-popover rd-menu-panel rd-account-panel" role="menu">
      <button type="button" role="menuitem" onClick={() => { setOpen(false); onSettings(); }}><Icon name="settings" size={16} /><span>Cài đặt</span></button>
      <hr />
      <button type="button" role="menuitem" onClick={() => { setOpen(false); onSignOut(); }}><Icon name="logout" size={16} /><span>Đăng xuất</span></button>
    </div>}
  </div>;
}

const CLOSED_KEY = "sourcelens-closed-projects";
function readClosed() {
  try { return new Set(JSON.parse(localStorage.getItem(CLOSED_KEY) || "[]")); } catch { return new Set(); }
}

function ReportRow({ report, selected, onOpen, actions }) {
  const active = report.id === selected?.id;
  return <li className="rd-side-row">
    <button type="button" className={`rd-side-item${active ? " active" : ""}`} aria-current={active ? "page" : undefined} onClick={() => onOpen(report.id)} title={report.file_name}>
      <StatusDot report={report} /><span className="rd-side-label">{report.file_name.replace(/\.pdf$/i, "")}</span>
    </button>
    {actions && <Menu floating className="rd-side-row-menu" label={`Tùy chọn ${report.file_name}`} items={[
      { label: "Đổi tên", onClick: () => actions.renameReport(report) },
      { label: "Xóa", danger: true, onClick: () => actions.deleteReport(report) },
    ]} />}
  </li>;
}

/** One project with its reports, folded or open, like a folder in Claude Code's session list. */
function ProjectGroup({ project, reports, open, onToggle, selected, onOpen, actions }) {
  const name = project.name;
  return <li className="rd-side-group">
    <div className="rd-side-row rd-side-group-head">
      <button type="button" className="rd-side-item rd-side-group-toggle" aria-expanded={open} onClick={onToggle} title={name}>
        <span className={`rd-side-chevron${open ? " open" : ""}`} aria-hidden="true"><Icon name="chevron" size={14} /></span>
        <span className="rd-side-label">{name}</span>
        {!open && reports.length > 0 && <span className="rd-side-count">{reports.length}</span>}
      </button>
      {actions && <span className="rd-side-row-actions">
        <button type="button" className="rd-icon-button" aria-label={`Tải lên vào ${name}`} title={`Tải lên vào ${name}`} onClick={() => actions.uploadTo(project)}><Icon name="upload" size={15} /></button>
        {/* The default project keeps its name: the server finds it by name, so renamed it would stop
            being the default, a new empty one would appear, and the old one could be deleted. */}
        {!isDefaultProject(project) && <Menu floating className="rd-side-row-menu" label={`Tùy chọn dự án ${name}`} items={[
          { label: "Đổi tên", onClick: () => actions.renameProject(project) },
          { label: "Xóa", danger: true, onClick: () => actions.deleteProject(project, reports) },
        ]} />}
      </span>}
    </div>
    {open && (reports.length
      ? <ul className="rd-side-group-list">{reports.map((report) => <ReportRow key={report.id} report={report} selected={selected} onOpen={onOpen} actions={actions} />)}</ul>
      : <p className="rd-side-empty rd-side-group-empty">Chưa có báo cáo</p>)}
  </li>;
}

/** The name field that opens under "Dự án" when a new project is made. Enter saves, Esc cancels. */
function NewProjectField({ onCreate, onDone }) {
  const [name, setName] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const submit = async (event) => {
    event.preventDefault();
    if (!name.trim()) { onDone(); return; }
    setBusy(true); setError("");
    try { await onCreate(name.trim()); onDone(); } catch (failure) { setError(failure.message); } finally { setBusy(false); }
  };
  return <form className="rd-side-new" onSubmit={submit}>
    <input className="rd-input" autoFocus maxLength={120} placeholder="Tên dự án" aria-label="Tên dự án mới" value={name} disabled={busy}
      onChange={(event) => { setName(event.target.value); setError(""); }} onKeyDown={(event) => { if (event.key === "Escape") { event.stopPropagation(); onDone(); } }} onBlur={() => { if (!name.trim() && !busy) onDone(); }} />
    {error && <p className="rd-error-text" role="alert">{error}</p>}
  </form>;
}

/**
 * Reports down the left, grouped by project, like the session list of Claude Code; app
 * settings and the account at the bottom. `projects` is null where the server keeps no
 * projects: the reports are then one plain list. `actions` adds the ⋯ menus, the upload
 * button on each project and "Dự án mới"; without it the list only opens reports.
 */
export function Sidebar({ open, onClose, reports, selected, uploading = null, projects = null, actions = null, onOpen, onHome, onNew, user, guest = false, onSignIn, onSettings, onSignOut, theme, onTheme, sound, onSound }) {
  const [query, setQuery] = useState("");
  const [closed, setClosed] = useState(readClosed);
  const [creating, setCreating] = useState(false);
  const navRef = useRef(null);
  const shown = reports.filter((report) => matchesQuery(report.file_name, query));
  const searching = Boolean(query.trim());
  const groups = projects?.length ? groupReports(shown, projects).filter((group) => !searching || group.reports.length) : null;
  const saveClosed = (change) => setClosed((current) => {
    const next = change(new Set(current));
    if (next === null) return current;
    try { localStorage.setItem(CLOSED_KEY, JSON.stringify([...next])); } catch { /* storage blocked */ }
    return next;
  });
  const toggle = (id) => saveClosed((next) => { if (next.has(id)) next.delete(id); else next.add(id); return next; });
  // Opening a report opens its project once; after that the chevron folds it like any other.
  const selectedProject = groups?.find((group) => group.reports.some((report) => report.id === selected?.id))?.project.id ?? null;
  useEffect(() => {
    if (selectedProject) saveClosed((next) => (next.delete(selectedProject) ? next : null));
  }, [selectedProject, selected?.id]);
  // The new-project field needs an account: it closes when the person signs out with it open.
  const canCreate = Boolean(actions?.createProject);
  useEffect(() => { if (!canCreate) setCreating(false); }, [canCreate]);
  // On a phone the sidebar is a drawer over the page: it takes focus when it opens, Esc closes it, and focus goes back.
  useEffect(() => {
    if (!open || !window.matchMedia?.("(max-width: 900px)").matches) return undefined;
    const before = document.activeElement;
    window.requestAnimationFrame(() => navRef.current?.querySelector(".rd-side-item.active, .rd-side-upload")?.focus());
    const onKey = (event) => { if (event.key === "Escape") { event.stopPropagation(); onClose(); } };
    document.addEventListener("keydown", onKey);
    return () => { document.removeEventListener("keydown", onKey); if (before instanceof HTMLElement && document.contains(before)) before.focus(); };
  }, [open, onClose]);
  return <>
    {open && <div className="rd-side-back" onClick={onClose} aria-hidden="true" />}
    <nav ref={navRef} className={`rd-side${open ? " open" : ""}`} aria-label="Báo cáo">
      <div className="rd-side-head">
        <button type="button" className="rd-brand" onClick={onHome}>
          <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" aria-hidden="true"><circle cx="11" cy="11" r="7" /><path d="M16 16l5 5" /><path d="M8 11h6" /></svg>
          <span>SourceLens</span>
        </button>
        <button type="button" className="rd-icon-button" aria-label="Ẩn thanh bên" title="Ẩn thanh bên" onClick={onClose}><Icon name="sidebar" /></button>
      </div>
      <button type="button" className="rd-button primary rd-side-upload" onClick={onNew}><Icon name="upload" size={16} />Tải lên</button>
      {reports.length > 5 && <label className="rd-side-search"><Icon name="search" size={15} /><input placeholder="Tìm báo cáo" aria-label="Tìm báo cáo" value={query} onChange={(event) => setQuery(event.target.value)} /></label>}
      <div className="rd-side-list">
        {groups
          ? <div className="rd-side-heading-row"><p className="rd-side-heading">Dự án</p>{actions?.createProject && <button type="button" className="rd-icon-button" aria-label="Dự án mới" title="Dự án mới" onClick={() => setCreating(true)}><Icon name="folderPlus" size={15} /></button>}</div>
          : reports.length > 0 && <p className="rd-side-heading">Báo cáo</p>}
        {creating && canCreate && <NewProjectField onCreate={actions.createProject} onDone={() => setCreating(false)} />}
        <ul>{uploading && <li><span className="rd-side-item rd-side-pending" role="status"><span className="rd-spinner small" aria-hidden="true" /><span className="rd-side-label">Đang tải lên {uploading.name}</span></span></li>}
          {groups
            ? groups.map(({ project, reports: items }) => <ProjectGroup key={project.id} project={project} reports={items} selected={selected} onOpen={onOpen} actions={actions}
              open={searching || !closed.has(project.id)} onToggle={() => { if (!searching) toggle(project.id); }} />)
            : shown.map((report) => <ReportRow key={report.id} report={report} selected={selected} onOpen={onOpen} actions={actions} />)}
        </ul>
        {reports.length > 0 && !shown.length && <p className="rd-side-empty">Không có kết quả</p>}
      </div>
      <div className="rd-side-foot">
        <div className="rd-side-controls">
          <div className="rd-icon-segment" role="radiogroup" aria-label="Giao diện">
            {THEMES.map((item) => <button key={item.value} type="button" role="radio" aria-checked={theme === item.value} aria-label={item.label} title={item.label} className={theme === item.value ? "active" : ""} onClick={() => onTheme(item.value)}><Icon name={item.icon} size={16} /></button>)}
          </div>
          <button type="button" className={`rd-icon-button${sound ? " on" : ""}`} aria-pressed={sound} aria-label="Âm báo khi đọc xong" title={sound ? "Âm báo: bật" : "Âm báo: tắt"} onClick={onSound}><Icon name={sound ? "bell" : "bellOff"} size={16} /></button>
        </div>
        {user && <AccountMenu user={user} onSettings={onSettings} onSignOut={onSignOut} />}
        {!user && onSignIn && <>
          {guest && <p className="rd-side-note">Báo cáo được giữ 7 ngày</p>}
          <button type="button" className="rd-side-item" onClick={() => onSignIn("login")}><Icon name="login" size={16} /><span className="rd-side-label">Đăng nhập</span></button>
        </>}
      </div>
    </nav>
  </>;
}

export function TopBar({ selected, sidebarOpen, onToggleSidebar, onHelp, menuItems }) {
  const meta = selected ? reportMeta(selected, { withDate: false }) : "";
  return <header className="rd-top">
    {!sidebarOpen && <button type="button" className="rd-icon-button" aria-label="Hiện thanh bên" title="Hiện thanh bên" onClick={onToggleSidebar}><Icon name="sidebar" /></button>}
    {selected && <div className="rd-top-title"><StatusDot report={selected} /><span><b>{selected.file_name}</b>{meta && <small>{meta}</small>}</span></div>}
    <div className="rd-top-actions">
      <button type="button" className="rd-icon-button" aria-label="Phím tắt" title="Phím tắt" onClick={onHelp}><Icon name="help" /></button>
      {selected && <Menu items={menuItems} />}
    </div>
  </header>;
}

export function Toasts({ toasts, onClose }) {
  return <div className="rd-toasts" aria-live="polite">{toasts.map((toast) => <div key={toast.id} className={`rd-toast ${toast.kind ?? ""}`} role={toast.kind === "error" ? "alert" : "status"}>
    {toast.kind === "ready" && <span className="rd-toast-check" aria-hidden="true">✓</span>}
    <p>{toast.text}</p>
    {toast.action && <button type="button" onClick={() => { toast.action.onClick(); onClose(toast.id); }}>{toast.action.label}</button>}
    <button type="button" className="rd-toast-close" aria-label="Đóng" onClick={() => onClose(toast.id)}>×</button>
  </div>)}</div>;
}

export function DropOverlay({ onFile }) {
  const [active, setActive] = useState(false);
  const depth = useRef(0);
  useEffect(() => {
    const hasFile = (event) => [...(event.dataTransfer?.types ?? [])].includes("Files");
    const enter = (event) => { if (!hasFile(event)) return; depth.current += 1; setActive(true); };
    const leave = () => { depth.current = Math.max(0, depth.current - 1); if (!depth.current) setActive(false); };
    const over = (event) => { if (hasFile(event)) event.preventDefault(); };
    const drop = (event) => { if (!hasFile(event)) return; event.preventDefault(); depth.current = 0; setActive(false); onFile(event.dataTransfer.files?.[0]); };
    window.addEventListener("dragenter", enter); window.addEventListener("dragleave", leave); window.addEventListener("dragover", over); window.addEventListener("drop", drop);
    return () => { window.removeEventListener("dragenter", enter); window.removeEventListener("dragleave", leave); window.removeEventListener("dragover", over); window.removeEventListener("drop", drop); };
  }, [onFile]);
  if (!active) return null;
  return <div className="rd-drop-overlay" aria-hidden="true"><div><b>Thả để tải lên</b></div></div>;
}

export function HelpDialog({ open, onClose }) {
  const closeRef = useRef(null);
  useEffect(() => { if (open) closeRef.current?.focus(); }, [open]);
  useEffect(() => {
    if (!open) return undefined;
    const onKey = (event) => { if (event.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);
  if (!open) return null;
  return <div className="rd-modal-back" onMouseDown={(event) => { if (event.target === event.currentTarget) onClose(); }}>
    <section className="rd-modal" role="dialog" aria-modal="true" aria-labelledby="rd-help-title">
      <h2 id="rd-help-title">Phím tắt</h2>
      <dl className="rd-keys"><div><dt><kbd>/</kbd></dt><dd>Đặt câu hỏi</dd></div><div><dt><kbd>←</kbd> <kbd>→</kbd></dt><dd>Trang trước, trang sau</dd></div><div><dt><kbd>Esc</kbd></dt><dd>Tắt đánh dấu trên trang</dd></div><div><dt><kbd>?</kbd></dt><dd>Xem phím tắt</dd></div></dl>
      <div className="rd-modal-actions"><button ref={closeRef} type="button" className="rd-button primary" onClick={onClose}>Đóng</button></div>
    </section>
  </div>;
}

/** Rename a report (with its ".pdf"), or anything named when `title` and `suffix=""` are given. */
export function RenameDialog({ report, onClose, onSave, title = "Đổi tên báo cáo", suffix = ".pdf", initial = null, maxLength = 200 }) {
  const [name, setName] = useState(() => initial ?? (report?.file_name ?? "").replace(/\.pdf$/i, ""));
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  useEffect(() => {
    const onKey = (event) => { if (event.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  if (!report) return null;
  const submit = async (event) => {
    event.preventDefault();
    if (!name.trim()) { setError("Nhập tên"); return; }
    setSaving(true); setError("");
    try { await onSave(report, `${name.trim()}${suffix}`); onClose(); } catch (failure) { setError(failure.message); } finally { setSaving(false); }
  };
  return <div className="rd-modal-back" onMouseDown={(event) => { if (event.target === event.currentTarget) onClose(); }}>
    <form className="rd-modal" role="dialog" aria-modal="true" aria-labelledby="rd-rename-title" onSubmit={submit}>
      <h2 id="rd-rename-title">{title}</h2>
      <label className="rd-field">Tên<span className={suffix ? "rd-input-suffix" : undefined}><input className="rd-input" autoFocus maxLength={maxLength} value={name} onChange={(event) => { setName(event.target.value); setError(""); }} />{suffix && <small>{suffix}</small>}</span></label>
      {error && <p className="rd-error-text" role="alert">{error}</p>}
      <div className="rd-modal-actions"><button type="button" className="rd-button" onClick={onClose}>Hủy</button><button type="submit" className="rd-button primary" disabled={saving}>{saving ? "Đang lưu…" : "Lưu"}</button></div>
    </form>
  </div>;
}

/** An in-app confirm: says what will happen and cannot be dismissed by accident. */
export function ConfirmDialog({ dialog, onClose }) {
  const [working, setWorking] = useState(false);
  const confirmRef = useRef(null);
  useEffect(() => { if (dialog) confirmRef.current?.focus(); }, [dialog]);
  useEffect(() => {
    if (!dialog) return undefined;
    const onKey = (event) => { if (event.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [dialog, onClose]);
  if (!dialog) return null;
  const run = async () => { setWorking(true); try { await dialog.onConfirm(); onClose(); } finally { setWorking(false); } };
  return <div className="rd-modal-back" onMouseDown={(event) => { if (event.target === event.currentTarget && !working) onClose(); }}>
    <section className="rd-modal" role="alertdialog" aria-modal="true" aria-labelledby="rd-confirm-title" aria-describedby="rd-confirm-text">
      <h2 id="rd-confirm-title">{dialog.title}</h2>
      <p id="rd-confirm-text" className="rd-small">{dialog.text}</p>
      <div className="rd-modal-actions"><button type="button" className="rd-button" onClick={onClose} disabled={working}>Hủy</button><button ref={confirmRef} type="button" className={`rd-button ${dialog.danger ? "danger" : "primary"}`} onClick={run} disabled={working}>{working ? dialog.busyLabel ?? "Đang xử lý…" : dialog.confirmLabel}</button></div>
    </section>
  </div>;
}
