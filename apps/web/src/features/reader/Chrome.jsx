import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useDialogFocus } from "../../shared/hooks/useDialogFocus.js";
import { Icon } from "./Icon.jsx";
import { reportMeta, StatusDot } from "./Home.jsx";
import { matchesQuery } from "./search.js";
import { groupReports, isDefaultProject } from "./useProjects.js";
import { PROJECT_DRAG_TYPE, useProjectLayout } from "./useProjectLayout.js";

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
  useLayoutEffect(() => {
    if (!open || !floating || !panelRef.current || !buttonRef.current) return;
    const box = buttonRef.current.getBoundingClientRect();
    const height = panelRef.current.getBoundingClientRect().height;
    setPlace({ position: "fixed", top: box.bottom + height + 12 > window.innerHeight ? Math.max(12, box.top - height - 6) : box.bottom + 6,
      left: Math.max(12, Math.min(box.left, window.innerWidth - 228)), right: "auto" });
  }, [open, floating]);
  useEffect(() => {
    if (!open) return undefined;
    const frame = requestAnimationFrame(() => panelRef.current?.querySelector("button:not([disabled])")?.focus());
    return () => cancelAnimationFrame(frame);
  }, [open]);
  const menuKeys = (event) => {
    const items = [...panelRef.current.querySelectorAll("button:not([disabled])")];
    const index = items.indexOf(document.activeElement);
    if (["ArrowDown", "ArrowUp", "Home", "End"].includes(event.key)) {
      event.preventDefault();
      const next = event.key === "Home" ? 0 : event.key === "End" ? items.length - 1 : (index + (event.key === "ArrowDown" ? 1 : -1) + items.length) % items.length;
      items[next]?.focus();
    }
    if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); setOpen(false); buttonRef.current?.focus(); }
    if (event.key === "Tab") setOpen(false);
  };
  const panel = open && <div ref={panelRef} className="rd-popover rd-menu-panel" role="menu" style={floating ? place : undefined} onKeyDown={menuKeys}>
    {items.filter(Boolean).map((item) => <button key={item.label} type="button" role="menuitem" disabled={item.disabled} className={item.danger ? "danger" : ""} onClick={() => { setOpen(false); buttonRef.current?.focus(); item.onClick(); }}>{item.label}</button>)}
  </div>;
  return <div className={`rd-menu ${className}`}>
    <button ref={buttonRef} type="button" className="rd-icon-button" aria-label={label} title={label} aria-expanded={open} aria-haspopup="menu" onClick={toggle}>
      <Icon name="more" size={floating ? 16 : 18} />
    </button>
    {floating && open ? createPortal(panel, buttonRef.current?.closest(".rd-app") ?? document.body) : panel}
  </div>;
}

const THEMES = [{ value: "system", icon: "monitor", label: "Tự động" }, { value: "light", icon: "sun", label: "Sáng" }, { value: "dark", icon: "moon", label: "Tối" }];

export function AccountMenu({ user, onSettings, onSignOut, top = false }) {
  const [open, setOpen] = useState(false);
  const buttonRef = useRef(null);
  const panelRef = useRef(null);
  useDismiss(open, () => setOpen(false), [buttonRef, panelRef]);
  useEffect(() => {
    if (!open) return undefined;
    const frame = requestAnimationFrame(() => panelRef.current?.querySelector("button")?.focus());
    return () => cancelAnimationFrame(frame);
  }, [open]);
  const keys = (event) => {
    const buttons = [...(panelRef.current?.querySelectorAll("button") ?? [])];
    const index = buttons.indexOf(document.activeElement);
    if (["ArrowDown", "ArrowUp", "Home", "End"].includes(event.key)) {
      event.preventDefault();
      const next = event.key === "Home" ? 0 : event.key === "End" ? buttons.length - 1 : (index + (event.key === "ArrowDown" ? 1 : -1) + buttons.length) % buttons.length;
      buttons[next]?.focus();
    }
    if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); setOpen(false); buttonRef.current?.focus(); }
    if (event.key === "Tab") setOpen(false);
  };
  const name = user.display_name || user.email || "";
  return <div className={`rd-account${top ? " rd-account-top" : ""}`}>
    <button ref={buttonRef} type="button" className="rd-side-item" aria-label={`Tài khoản ${name}`} title={name} aria-haspopup="menu" aria-expanded={open} onClick={() => setOpen((value) => !value)}>
      <span className="rd-avatar" aria-hidden="true">{name.trim().charAt(0).toUpperCase() || "?"}</span><span className="rd-side-label">{name}</span>
    </button>
    {open && <div ref={panelRef} className="rd-popover rd-menu-panel rd-account-panel" role="menu" onKeyDown={keys}>
      <button type="button" role="menuitem" onClick={() => { setOpen(false); onSettings?.(); }}><Icon name="settings" size={16} /><span>Cài đặt</span></button>
      <hr />
      <button type="button" role="menuitem" onClick={() => { setOpen(false); onSignOut?.(); }}><Icon name="logout" size={16} /><span>Đăng xuất</span></button>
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
    <button type="button" className={`rd-side-item${active ? " active" : ""}`} aria-current={active ? "page" : undefined} aria-label={report.file_name.replace(/\.pdf$/i, "")} onClick={() => onOpen(report.id)} title={report.file_name}>
      <StatusDot report={report} /><span className="rd-side-label">{report.file_name.replace(/\.pdf$/i, "")}</span>
    </button>
    {actions && <Menu floating className="rd-side-row-menu" label={`Tùy chọn ${report.file_name}`} items={[
      { label: "Đổi tên", onClick: () => actions.renameReport(report) },
      actions.chooseFolder && report.projectId && { label: "Chọn thư mục…", onClick: () => actions.chooseFolder(report) },
      { label: "Xóa", danger: true, onClick: () => actions.deleteReport(report) },
    ]} />}
  </li>;
}

function flattenFolders(folders, projectId) {
  const children = new Map();
  for (const folder of folders ?? []) {
    const key = folder.parent_id ?? null;
    children.set(key, [...(children.get(key) ?? []), folder]);
  }
  const result = [];
  const visit = (parentId, depth) => {
    for (const folder of children.get(parentId) ?? []) {
      result.push({ ...folder, project_id: projectId, depth });
      visit(folder.id, depth + 1);
    }
  };
  visit(null, 0);
  return result;
}

function FolderRow({ folder, folders, reports, project, selected, onOpen, actions, depth = 0, ancestors = [], searching = false }) {
  const [open, setOpen] = useState(true);
  if (ancestors.includes(folder.id)) return null;
  const nested = folders.filter((item) => item.parent_id === folder.id);
  const files = reports.filter((item) => item.folder_id === folder.id);
  return <li className="rd-folder-branch" data-folder-id={folder.id}>
    <div className="rd-side-row rd-side-folder-row" style={{ "--folder-depth": depth }}>
      <button type="button" className="rd-side-item rd-side-folder" aria-label={`Thư mục ${folder.name}`} aria-expanded={searching || open} title={folder.name} onClick={() => setOpen((value) => !value)}>
        <span className={`rd-side-chevron${searching || open ? " open" : ""}`}><Icon name="chevron" size={12} /></span><Icon name="folder" size={15} /><span className="rd-side-label">{folder.name}</span><small className="rd-folder-count">{files.length}</small>
      </button>
      {actions?.createFolder && <Menu floating className="rd-side-row-menu" label={`Tùy chọn thư mục ${folder.name}`} items={[
        { label: "Tải lên vào thư mục", onClick: () => actions.uploadTo({ ...project, folderId: folder.id }) },
        { label: "Thư mục con mới", onClick: () => actions.createFolder(project, folder) },
        { label: "Sửa thư mục", onClick: () => actions.editFolder(project, folder) },
        { label: "Xóa thư mục", danger: true, onClick: () => actions.deleteFolder(project, folder) },
      ]} />}
    </div>
    {(searching || open) && <ul className="rd-folder-children">
      {nested.map((child) => <FolderRow key={child.id} folder={child} folders={folders} reports={reports} project={project} selected={selected} onOpen={onOpen} actions={actions} depth={depth + 1} ancestors={[...ancestors, folder.id]} searching={searching} />)}
      {files.map((report) => <ReportRow key={report.id} report={report} selected={selected} onOpen={onOpen} actions={actions} />)}
      {!nested.length && !files.length && <li className="rd-folder-empty">Chưa có tài liệu</li>}
    </ul>}
  </li>;
}

/** One project with its reports, folded or open, like a folder in Claude Code's session list. */
function ProjectGroup({ project, reports, folders, open, onToggle, selected, onOpen, actions, pinned, onPin, onMoveUp, onMoveDown, dragging, dropSide, onProjectDragStart, onProjectDragEnd, folderState, searching = false }) {
  const name = project.name;
  const flatFolders = flattenFolders(folders, project.id);
  const folderIds = new Set((folders ?? []).map((item) => item.id));
  const rootFolders = (folders ?? []).filter((item) => !item.parent_id || !folderIds.has(item.parent_id));
  const rootReports = reports.filter((report) => !report.folder_id || !folderIds.has(report.folder_id));
  const suppressClickUntil = useRef(0);
  const startDrag = (event) => {
    event.dataTransfer.effectAllowed = "move";
    event.dataTransfer.setData(PROJECT_DRAG_TYPE, project.id);
    event.dataTransfer.setDragImage?.(event.currentTarget.closest(".rd-side-group-head"), 24, 16);
    onProjectDragStart(project.id);
  };
  const endDrag = () => { suppressClickUntil.current = Date.now() + 200; onProjectDragEnd(); };
  return <li data-project-id={project.id} className={`rd-side-group${dragging ? " is-dragging" : ""}${dropSide ? ` drop-${dropSide}` : ""}`}>
    <div className="rd-side-row rd-side-group-head">
      <button type="button" className="rd-project-grip" draggable aria-label={`Đổi vị trí ${name}`} aria-description="Kéo trong cùng nhóm ghim hoặc dùng phím mũi tên lên, xuống để đổi thứ tự" title="Kéo hoặc dùng phím ↑ ↓ để đổi thứ tự"
        onKeyDown={(event) => {
          if (event.key === "ArrowUp" || event.key === "ArrowDown") { event.preventDefault(); (event.key === "ArrowUp" ? onMoveUp : onMoveDown)?.(); }
        }}
        onDragStart={startDrag} onDragEnd={endDrag}>
        <Icon name="grip" size={14} />
      </button>
      <button type="button" draggable className={`rd-side-item rd-side-group-toggle${reports.some((report) => report.id === selected?.id) ? " contains-active" : ""}`} aria-expanded={open}
        onClick={() => { if (Date.now() >= suppressClickUntil.current) onToggle(); }} title={name}
        aria-description="Kéo hàng tên để đổi vị trí. Nhấn để mở hoặc thu gọn dự án."
        onDragStart={startDrag} onDragEnd={endDrag}>
        <span className={`rd-side-chevron${open ? " open" : ""}`} aria-hidden="true"><Icon name="chevron" size={14} /></span>
        <span className="rd-side-label">{name}</span>
        {pinned && <span className="rd-project-pin" title="Đã ghim"><Icon name="pin" size={13} /></span>}
        {!open && (reports.length > 0 || folders?.length > 0) && <span className="rd-side-count">{reports.length + (folders?.length ?? 0)}</span>}
      </button>
      <span className="rd-side-row-actions">
        {actions && <button type="button" className="rd-icon-button" aria-label={"Tải lên vào " + name} title={"Tải lên vào " + name} onClick={() => actions.uploadTo(project)}><Icon name="upload" size={15} /></button>}
        <Menu floating className="rd-side-row-menu" label={"Tùy chọn dự án " + name} items={[
          actions?.createFolder && { label: "Thư mục mới", onClick: () => actions.createFolder(project) },
          { label: pinned ? "Bỏ ghim dự án" : "Ghim dự án", onClick: onPin },
          { label: "Đưa lên", disabled: !onMoveUp, onClick: onMoveUp },
          { label: "Đưa xuống", disabled: !onMoveDown, onClick: onMoveDown },
          ...(actions && !isDefaultProject(project) ? [
            { label: "Đổi tên", onClick: () => actions.renameProject(project) },
            { label: "Xóa", danger: true, onClick: () => actions.deleteProject(project, reports) },
          ] : []),
        ]} />
      </span>
    </div>
    {open && <ul className="rd-side-group-list">
      {folderState?.loading && !folders && <li className="rd-folder-empty" role="status">Đang mở thư mục…</li>}
      {folderState?.error && <li className="rd-folder-error"><span>Chưa tải được thư mục.</span><button type="button" className="rd-link" onClick={() => actions?.loadFolders?.(project, { force: true }).catch(() => {})}>Thử lại</button></li>}
      {rootFolders.map((folder) => <FolderRow key={folder.id} folder={folder} folders={folders ?? []} reports={reports} project={project} selected={selected} onOpen={onOpen} actions={actions} searching={searching} />)}
      {rootReports.map((report) => <ReportRow key={report.id} report={report} selected={selected} onOpen={onOpen} actions={actions} />)}
      {!reports.length && !flatFolders.length && <li><p className="rd-side-empty rd-side-group-empty">Dự án đang trống</p></li>}
    </ul>}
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
export function Sidebar({ open, onClose, reports, selected, uploading = null, projects = null, projectFolders = {}, folderStatus = {}, projectError = "", onRetryProjects = null, actions = null, onOpen, onHome, onNew, user, guest = false, onSignIn, onSettings, onTrash, activeScene, onSignOut, theme, onTheme, sound, onSound }) {
  const [query, setQuery] = useState("");
  const [closed, setClosed] = useState(readClosed);
  const [creating, setCreating] = useState(false);
  const [draggedProject, setDraggedProject] = useState(null);
  const [dropTarget, setDropTarget] = useState(null);
  const navRef = useRef(null);
  const projectListRef = useRef(null);
  const shown = reports.filter((report) => matchesQuery(report.file_name, query) || matchesQuery(projects?.find((project) => project.id === report.projectId)?.name ?? "", query) || matchesQuery(projectFolders[report.projectId]?.find((folder) => folder.id === report.folder_id)?.name ?? "", query));
  const searching = Boolean(query.trim());
  const groups = projects?.length ? groupReports(shown, projects) : null;
  const projectLayout = useProjectLayout(groups, user?.id ?? "guest", projectListRef);
  const visibleGroups = projectLayout.ordered.filter((group) => !searching || group.reports.length || matchesQuery(group.project.name, query));
  const endDrag = () => { setDraggedProject(null); setDropTarget(null); };
  const acceptsProject = (event) => draggedProject && [...(event.dataTransfer?.types ?? [])].includes(PROJECT_DRAG_TYPE);
  // Hit-test the full list, including gaps and the space after the last project.
  const insertionAt = (clientY) => {
    const pinned = projectLayout.pinned.includes(draggedProject);
    const peers = [...(projectListRef.current?.querySelectorAll(":scope > [data-project-id]") ?? [])]
      .filter((node) => node.dataset.projectId !== draggedProject && projectLayout.pinned.includes(node.dataset.projectId) === pinned);
    for (const node of peers) {
      const box = node.getBoundingClientRect();
      if (clientY < box.top + box.height / 2) return { id: node.dataset.projectId, side: "before" };
    }
    const last = peers.at(-1);
    return last ? { id: last.dataset.projectId, side: "after" } : null;
  };
  useEffect(() => {
    for (const project of projects ?? []) {
      if (!closed.has(project.id) && projectFolders[project.id] == null && !folderStatus[project.id]?.loading && !folderStatus[project.id]?.error) actions?.loadFolders?.(project).catch(() => {});
    }
  }, [projects, closed, projectFolders, folderStatus, actions?.loadFolders]);
  const saveClosed = (change) => setClosed((current) => {
    const next = change(new Set(current));
    if (next === null) return current;
    try { localStorage.setItem(CLOSED_KEY, JSON.stringify([...next])); } catch { /* storage blocked */ }
    return next;
  });
  const toggle = (id) => saveClosed((next) => { if (next.has(id)) next.delete(id); else next.add(id); return next; });
  const selectedProject = groups?.find((group) => group.reports.some((report) => report.id === selected?.id))?.project.id ?? null;
  useEffect(() => {
    if (selectedProject) saveClosed((next) => (next.delete(selectedProject) ? next : null));
  }, [selectedProject, selected?.id]);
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
      <label className="rd-side-search"><Icon name="search" size={15} /><input placeholder="Tìm tài liệu hoặc dự án" aria-label="Tìm báo cáo" value={query} onChange={(event) => setQuery(event.target.value)} />{query && <button type="button" aria-label="Xóa tìm kiếm" onClick={() => setQuery("")}><Icon name="close" size={13} /></button>}</label>
      {projectError && <div className="rd-folder-error" role="status"><span>Chưa cập nhật được dự án.</span><button type="button" className="rd-link" onClick={onRetryProjects}>Thử lại</button></div>}
      <div className={`rd-side-list${draggedProject ? " sorting-projects" : ""}`} role="region" aria-label="Danh sách dự án"
        onDragOver={(event) => {
          if (!acceptsProject(event)) return;
          event.preventDefault(); event.dataTransfer.dropEffect = "move";
          const target = insertionAt(event.clientY);
          setDropTarget((current) => current?.id === target?.id && current?.side === target?.side ? current : target);
          const box = event.currentTarget.getBoundingClientRect();
          if (event.clientY < box.top + 32) event.currentTarget.scrollTop -= 12;
          else if (event.clientY > box.bottom - 32) event.currentTarget.scrollTop += 12;
        }}
        onDragLeave={(event) => { if (!event.currentTarget.contains(event.relatedTarget)) setDropTarget(null); }}
        onDrop={(event) => {
          if (!acceptsProject(event)) return;
          event.preventDefault(); event.stopPropagation();
          const target = insertionAt(event.clientY);
          if (target) projectLayout.move(draggedProject, target.id, target.side === "after");
          endDrag();
        }}>
        {groups
          ? <div className="rd-side-heading-row"><p className="rd-side-heading">Dự án</p>{actions?.createProject && <button type="button" className="rd-icon-button" aria-label="Dự án mới" title="Dự án mới" onClick={() => setCreating(true)}><Icon name="folderPlus" size={15} /></button>}</div>
          : reports.length > 0 && <p className="rd-side-heading">Báo cáo</p>}
        {creating && canCreate && <NewProjectField onCreate={actions.createProject} onDone={() => setCreating(false)} />}
        <p className="rd-visually-hidden" role="status" aria-live="polite">{projectLayout.announcement}</p>
        <ul ref={projectListRef} className="rd-project-list">{uploading && <li><span className="rd-side-item rd-side-pending" role="status"><span className="rd-spinner small" aria-hidden="true" /><span className="rd-side-label">Đang tải lên {uploading.name}</span></span></li>}
          {groups
            ? visibleGroups.map(({ project, reports: items }) => {
              const pinned = projectLayout.pinned.includes(project.id);
              const peers = projectLayout.ordered.filter((item) => projectLayout.pinned.includes(item.project.id) === pinned);
              const index = peers.findIndex((item) => item.project.id === project.id);
              return <ProjectGroup key={project.id} project={project} reports={items} folders={projectFolders[project.id]} folderState={folderStatus[project.id]} searching={searching} selected={selected} onOpen={onOpen} actions={actions}
                pinned={pinned} onPin={() => projectLayout.pin(project.id)}
                onMoveUp={index > 0 ? () => projectLayout.move(project.id, peers[index - 1].project.id) : null}
                onMoveDown={index < peers.length - 1 ? () => projectLayout.move(project.id, peers[index + 1].project.id, true) : null}
                dragging={draggedProject === project.id} dropSide={dropTarget?.id === project.id ? dropTarget.side : null}
                onProjectDragStart={setDraggedProject} onProjectDragEnd={endDrag}
                open={searching || !closed.has(project.id)} onToggle={() => {
                  if (searching) return;
                  if (closed.has(project.id) && projectFolders[project.id] == null) actions?.loadFolders?.(project).catch(() => {});
                  toggle(project.id);
                }} />;
            })
            : shown.map((report) => <ReportRow key={report.id} report={report} selected={selected} onOpen={onOpen} actions={actions} />)}
        </ul>
        {reports.length > 0 && !shown.length && <p className="rd-side-empty">Không có kết quả</p>}
        {!reports.length && !groups && <p className="rd-side-empty rd-side-intro">Tài liệu bạn tải lên sẽ xuất hiện ở đây.</p>}
      </div>
      <div className="rd-side-foot">
        <div className="rd-side-controls">
          <div className="rd-icon-segment" role="radiogroup" aria-label="Giao diện">
            {THEMES.map((item) => <button key={item.value} type="button" role="radio" aria-checked={theme === item.value} aria-label={item.label} title={item.label} className={theme === item.value ? "active" : ""} onClick={() => onTheme(item.value)}><Icon name={item.icon} size={16} /></button>)}
          </div>
          <button type="button" className={`rd-icon-button${sound ? " on" : ""}`} aria-pressed={sound} aria-label="Âm báo khi đọc xong" title={sound ? "Âm báo: bật" : "Âm báo: tắt"} onClick={onSound}><Icon name={sound ? "bell" : "bellOff"} size={16} /></button>
        </div>
        {user && onTrash && <button type="button" className={`rd-side-item${activeScene === "trash" ? " active" : ""}`} aria-current={activeScene === "trash" ? "page" : undefined} onClick={onTrash}><Icon name="trash" size={16} /><span className="rd-side-label">Thùng rác</span></button>}
        {user && <button type="button" className={`rd-side-item${activeScene === "settings" ? " active" : ""}`} aria-current={activeScene === "settings" ? "page" : undefined} onClick={onSettings}><Icon name="settings" size={16} /><span className="rd-side-label">Cài đặt tài khoản</span></button>}
        {!user && onSignIn && <>
          {guest && <p className="rd-side-note">Báo cáo được giữ 7 ngày</p>}
          <button type="button" className="rd-side-item" onClick={() => onSignIn("login")}><Icon name="login" size={16} /><span className="rd-side-label">Đăng nhập</span></button>
        </>}
      </div>
    </nav>
  </>;
}

export function TopBar({ selected, sidebarOpen, onToggleSidebar, onHelp, menuItems, onHome, user = null, onSignIn, onSettings, onSignOut }) {
  const meta = selected ? reportMeta(selected, { withDate: false }) : "";
  return <header className="rd-top">
    {!sidebarOpen && <button type="button" className="rd-icon-button" aria-label="Hiện thanh bên" title="Hiện thanh bên" onClick={onToggleSidebar}><Icon name="sidebar" /></button>}
    {!selected && <button type="button" className="rd-brand rd-top-brand" onClick={onHome}><Icon name="search" size={19} /><span>SourceLens</span></button>}
    {selected && <div className="rd-top-title"><StatusDot report={selected} /><span><b>{selected.file_name}</b>{meta && <small>{meta}</small>}</span></div>}
    <div className="rd-top-actions">
      <button type="button" className="rd-icon-button" aria-label="Phím tắt" title="Phím tắt" onClick={onHelp}><Icon name="help" /></button>
      {selected && <Menu items={menuItems} />}
      {user ? <AccountMenu top user={user} onSettings={onSettings} onSignOut={onSignOut} /> : onSignIn && <button type="button" className="rd-button" onClick={() => onSignIn("login")}>Đăng nhập</button>}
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
  const panelRef = useDialogFocus(open, { onClose, initialFocus: closeRef });
  useEffect(() => {
    if (!open) return undefined;
    const onKey = (event) => { if (event.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);
  if (!open) return null;
  return <div className="rd-modal-back" onMouseDown={(event) => { if (event.target === event.currentTarget) onClose(); }}>
    <section ref={panelRef} className="rd-modal" role="dialog" aria-modal="true" aria-labelledby="rd-help-title">
      <h2 id="rd-help-title">Phím tắt</h2>
      <dl className="rd-keys"><div><dt><kbd>Ctrl</kbd> + <kbd>K</kbd></dt><dd>Tìm tài liệu và dự án</dd></div><div><dt><kbd>/</kbd></dt><dd>Đặt câu hỏi</dd></div><div><dt><kbd>←</kbd> <kbd>→</kbd></dt><dd>Trang trước, trang sau khi đang chọn vùng tài liệu</dd></div><div><dt><kbd>Esc</kbd></dt><dd>Tắt đánh dấu trên trang</dd></div><div><dt><kbd>?</kbd></dt><dd>Xem phím tắt</dd></div></dl>
      <div className="rd-modal-actions"><button ref={closeRef} type="button" className="rd-button primary" onClick={onClose}>Đóng</button></div>
    </section>
  </div>;
}

/** Preserve a document's original extension; projects have no extension. */
export function RenameDialog({ report, onClose, onSave, title = "Đổi tên tài liệu", suffix = null, initial = null, maxLength = 200 }) {
  const extension = suffix === null ? ((report?.file_name ?? "").match(/\.[^.]+$/)?.[0] ?? "") : suffix;
  const [name, setName] = useState(() => initial ?? (report?.file_name ?? "").replace(/\.[^.]+$/, ""));
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const panelRef = useDialogFocus(Boolean(report), { onClose, busy: saving });
  if (!report) return null;
  const submit = async (event) => {
    event.preventDefault();
    if (!name.trim()) { setError("Nhập tên"); return; }
    setSaving(true); setError("");
    try { await onSave(report, `${name.trim()}${extension}`); onClose(); } catch (failure) { setError(failure.message); } finally { setSaving(false); }
  };
  return <div className="rd-modal-back" onMouseDown={(event) => { if (event.target === event.currentTarget && !saving) onClose(); }}>
    <form ref={panelRef} className="rd-modal" role="dialog" aria-modal="true" aria-labelledby="rd-rename-title" aria-busy={saving} onSubmit={submit}>
      <h2 id="rd-rename-title">{title}</h2>
      <label className="rd-field">Tên<span className={extension ? "rd-input-suffix" : undefined}><input className="rd-input" autoFocus disabled={saving} maxLength={maxLength} value={name} onChange={(event) => { setName(event.target.value); setError(""); }} />{extension && <small>{extension}</small>}</span></label>
      {error && <p className="rd-error-text" role="alert">{error}</p>}
      <div className="rd-modal-actions"><button type="button" className="rd-button" disabled={saving} onClick={onClose}>Hủy</button><button type="submit" className="rd-button primary" disabled={saving}>{saving ? "Đang lưu…" : "Lưu"}</button></div>
    </form>
  </div>;
}

/** An in-app confirm: says what will happen and cannot be dismissed by accident. */
export function ConfirmDialog({ dialog, onClose }) {
  const [working, setWorking] = useState(false);
  const [error, setError] = useState("");
  const cancelRef = useRef(null);
  const confirmRef = useRef(null);
  const panelRef = useDialogFocus(Boolean(dialog), { onClose, busy: working, initialFocus: dialog?.danger ? cancelRef : confirmRef });
  useEffect(() => { setError(""); }, [dialog]);
  if (!dialog) return null;
  const run = async () => { if (working) return; setWorking(true); setError(""); try { await dialog.onConfirm(); onClose(); } catch (failure) { setError(failure.message || "Chưa thực hiện được. Hãy thử lại."); } finally { setWorking(false); } };
  return <div className="rd-modal-back" onMouseDown={(event) => { if (event.target === event.currentTarget && !working) onClose(); }}>
    <section ref={panelRef} className="rd-modal" role="alertdialog" aria-busy={working} aria-modal="true" aria-labelledby="rd-confirm-title" aria-describedby="rd-confirm-text">
      <h2 id="rd-confirm-title">{dialog.title}</h2>
      <p id="rd-confirm-text" className="rd-small">{dialog.text}</p>
      {error && <p className="rd-error-text" role="alert">{error}</p>}
      <div className="rd-modal-actions"><button ref={cancelRef} type="button" className="rd-button" onClick={onClose} disabled={working}>Hủy</button><button ref={confirmRef} type="button" className={`rd-button ${dialog.danger ? "danger" : "primary"}`} onClick={run} disabled={working}>{working ? dialog.busyLabel ?? "Đang xử lý…" : dialog.confirmLabel}</button></div>
    </section>
  </div>;
}
