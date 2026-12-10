import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { request } from "../../shared/api/client.js";
import { useTheme } from "../theme/ThemeProvider.jsx";
import { MOVED_KEY } from "../auth/AuthGate.jsx";
import { AskBox } from "./AskBox.jsx";
import { Icon } from "./Icon.jsx";
import { ConfirmDialog, DropOverlay, HelpDialog, RenameDialog, Sidebar, Toasts, TopBar } from "./Chrome.jsx";
import { DataPanel, withSavedRevision } from "./DataPanel.jsx";
import { Home, SAMPLE_URL } from "./Home.jsx";
import { DocumentFolderDialog, FolderDialog } from "./LibraryDialogs.jsx";
import { AnswerCard, BriefCard, FailedCard, PendingCard, ReadingCard } from "./Notes.jsx";
import { CellCard } from "./CellCard.jsx";
import { ChartCard } from "./ChartCard.jsx";
import { chartData, loadCharts, MAX_CHARTS, saveCharts } from "./charts.js";
import { cellName, cellUnsure, selectionQuestions } from "./cells.js";
import { scrollBehavior, valueWithUnit } from "./format.js";
import { PdfStage } from "./PdfStage.jsx";
import { SourceViewer } from "./SourceViewer.jsx";
import { isOpenProblem, useDismissed } from "./dismissed.js";
import { buildBriefing, readingCells } from "./reportChecks.js";
import { setSoundEnabled, soundEnabled, unlockSound, useReadySignal } from "./signals.js";
import { isProcessing, useReports } from "./useReports.js";
import { useConversation } from "./useConversation.js";
import { useScopedState } from "../../shared/hooks/useScopedState.js";
import { useReportResource } from "./useReportResource.js";
import { useReaderDraft } from "./useReaderDraft.js";
import { conversationTimeline } from "./conversationTimeline.js";
import { ConversationViewport } from "./ConversationViewport.jsx";
import { ReaderPanels } from "./ReaderPanels.jsx";
import { groupReports, useProjects } from "./useProjects.js";
import { useSwaps } from "./useSwaps.js";
import "./reader.css";

/** The re-read toast: old answers that used a changed number need asking again (from the audit). */
export function rereadSummary(report) {
  const flagged = report.extraction_history?.at(-1)?.affected_message_ids?.length ?? 0;
  return `Đã đọc lại ${report.file_name}${flagged ? ` · ${flagged} câu trả lời cần hỏi lại` : ""}`;
}

const SIDEBAR_KEY = "sourcelens-sidebar";
const PROMPT_KEY = "sourcelens-signin-prompt-closed";
const narrowScreen = () => Boolean(window.matchMedia?.("(max-width: 900px)").matches);
function initialSidebar() {
  if (narrowScreen()) return false;
  try { return localStorage.getItem(SIDEBAR_KEY) !== "0"; } catch { return true; }
}

export default function ReaderApp({ user = null, onSignOut = null, onNavigate, startGuest = null, openSignIn = null }) {
  const { preference, setPreference } = useTheme();
  const reports = useReports({ user, startGuest });
  const isGuest = Boolean(user?.is_guest);
  const account = user && !isGuest ? user : null;
  const projects = useProjects({ user });
  const { selected } = reports;
  const conversation = useConversation(selected, user?.id ?? "anonymous");
  const activeReply = conversation.notes.findLast((note) => note.reply?.status === "processing" || note.reply?.structured_answer?.presentation === "processing_v1")?.reply;
  const activePending = conversation.pending.findLast((item) => ["asking", "sent"].includes(item.status));
  const timeline = useMemo(() => conversationTimeline(conversation.notes, conversation.pending), [conversation.notes, conversation.pending]);
  const [focus, setFocus] = useState(null);
  const [openCell, setOpenCell] = useState(null);
  const [selection, setSelection] = useState([]);
  const [askingSelection, setAskingSelection] = useState(false);
  const { question, setQuestion, memory: readerUi, scope: draftKey } = useReaderDraft(selected, user?.id ?? "anonymous");
  const [folderDialog, setFolderDialog] = useState(null);
  const [locating, setLocating] = useState(null);
  const [toasts, setToasts] = useState([]);
  const [helpOpen, setHelpOpen] = useState(false);
  const [dataOpen, setDataOpen] = useScopedState(draftKey, false);
  const [sound, setSound] = useState(soundEnabled);
  const [sidebarOpen, setSidebarOpenState] = useState(initialSidebar);
  const setSidebarOpen = useCallback((open) => {
    setSidebarOpenState(open);
    if (!narrowScreen()) { try { localStorage.setItem(SIDEBAR_KEY, open ? "1" : "0"); } catch { /* storage blocked */ } }
  }, []);
  // On a phone the sidebar is a drawer: it closes after a pick.
  const pickReport = useCallback((id) => { reports.select(id); if (narrowScreen()) setSidebarOpenState(false); }, [reports, setSidebarOpen]);
  const [renaming, setRenaming] = useState(null);
  const [renamingProject, setRenamingProject] = useState(null);
  const [confirm, setConfirm] = useState(null);
  // The project the file being picked goes into: set by pickFile right before the picker opens and
  // read only by that picker's change event.
  const uploadProject = useRef(null);
  // The calculation input under the pointer or keyboard focus, outlined on the page.
  const [peekKey, setPeekKey] = useState(null);
  // Charts drawn from selections, per report, kept in this browser.
  // Tagged with their report, so one render after switching never draws the old report's charts on the new numbers.
  const [chartState, setChartState] = useState({ report: null, list: [] });
  // The chart bar a cell card was opened from, to return to when it closes.
  const chartReturn = useRef(null);
  const askRef = useRef(null);
  const readerPanelsRef = useRef(null);
  const uploadRef = useRef(null);

  const toast = useCallback((item) => {
    const id = `${Date.now()}-${Math.random()}`;
    // A toast with a group replaces the earlier toast of that group ("uploaded" gives way to "ready").
    setToasts((items) => [...items.filter((entry) => !item.group || entry.group !== item.group).slice(-2), { ...item, id }]);
    // One with a button ("Hoàn tác", "Mở") stays longer, so there is time to reach it; a busy one stays until replaced.
    if (!item.busy) window.setTimeout(() => setToasts((items) => items.filter((entry) => entry.id !== id)), item.life ?? (item.kind === "error" ? 9000 : item.action ? 10000 : 6000));
    return id;
  }, []);
  const closeToast = useCallback((id) => setToasts((items) => items.filter((entry) => entry.id !== id)), []);
  // Shown once after a guest signs in: their reports moved into the account.
  useEffect(() => {
    let moved = 0;
    try { moved = Number(sessionStorage.getItem(MOVED_KEY) || 0); sessionStorage.removeItem(MOVED_KEY); } catch { /* storage blocked */ }
    if (moved > 0) toast({ text: `Đã chuyển ${moved} báo cáo vào tài khoản` });
  }, [toast]);
  // One quiet prompt per visit, after a guest's first answer: sign in to keep the report.
  const [promptClosed, setPromptClosed] = useState(() => { try { return sessionStorage.getItem(PROMPT_KEY) === "1"; } catch { return false; } });
  const closePrompt = () => { setPromptClosed(true); try { sessionStorage.setItem(PROMPT_KEY, "1"); } catch { /* storage blocked */ } };

  const focusOn = useCallback((next) => {
    if (next?.page || next?.source_region_id || next?.origins?.length) readerPanelsRef.current?.showDocument({ focus: true });
    setFocus(next?.page || next?.source_region_id || next?.origins?.length ? { ...next, nonce: Date.now() } : null);
    // On narrow screens the page sits above the notes: bring it into view.
    if ((next?.page || next?.source_region_id || next?.origins?.length) && window.matchMedia?.("(max-width: 1000px)").matches) document.querySelector(".rd-stage-wrap")?.scrollIntoView({ behavior: scrollBehavior(), block: "start" });
  }, []);
  const clearFocus = useCallback(() => setFocus(null), []);
  useEffect(() => { setChartState({ report: selected?.id ?? null, list: selected ? loadCharts(selected.id) : [] }); setPeekKey(null); }, [selected?.id]);
  const charts = chartState.report === selected?.id ? chartState.list : [];
  const changeCharts = useCallback((update) => setChartState((state) => {
    if (!selected || state.report !== selected.id) return state;
    const list = update(state.list);
    saveCharts(selected.id, list);
    return { ...state, list };
  }), [selected?.id]);
  useEffect(() => { setFocus(null); setOpenCell(null); setSelection([]); setAskingSelection(false); document.title = selected ? `${selected.file_name} · SourceLens` : "SourceLens"; }, [selected?.id]);

  // Only reports this tab uploaded or re-read, or the one open: on a shared account other people's uploads stay quiet.
  useReadySignal(reports.reports, useCallback((event) => {
    const mine = event.report.id === selected?.id;
    if (event.kind === "ready" && (event.report.extraction_history?.length ?? 0) > 1) {
      toast({ kind: "ready", group: `report-${event.report.id}`, text: rereadSummary(event.report) });
    } else if (event.kind === "ready") {
      toast({ kind: "ready", group: `report-${event.report.id}`, text: `${event.report.file_name} đã sẵn sàng`, action: mine ? null : { label: "Mở", onClick: () => reports.select(event.report.id) } });
      if (mine) window.setTimeout(() => askRef.current?.focus(), 300);
    } else {
      toast({ kind: "error", group: `report-${event.report.id}`, text: `Không đọc được ${event.report.file_name}.` });
    }
  }, [selected?.id, toast, reports]), useCallback((report) => report.id === selected?.id || reports.isMine(report.id), [selected?.id, reports]));
  // The open report was deleted elsewhere: say so once, instead of a silent jump home.
  useEffect(() => {
    if (reports.lost == null) return;
    toast({ kind: "error", text: reports.lost ? `${reports.lost} không còn nữa. Có thể đã bị xóa.` : "Không tìm thấy báo cáo này. Có thể đã bị xóa." });
    reports.clearLost();
  }, [reports.lost]);

  // The same bounded, version-scoped resources feed the reader, summary and inspector.
  const pdfReady = selected?.extraction_status === "ready" && (selected?.source_format ?? "pdf") === "pdf";
  const evidence = useReportResource("evidences", selected, user?.id ?? "anonymous");
  const overview = useReportResource("brief", selected, user?.id ?? "anonymous");
  const briefAnswer = overview.data?.brief?.structured_answer;
  const brief = { status: briefAnswer ? "ready" : overview.loading ? "loading" : overview.error ? overview.error.code === "BRIEF_UNAVAILABLE" ? "unavailable" : "error" : overview.data?.status === "unavailable" ? "unavailable" : "idle",
    answer: briefAnswer, error: overview.error, refreshing: Boolean(overview.loading && briefAnswer), refreshError: Boolean(overview.error && briefAnswer) };
  const briefing = useMemo(() => evidence.data ? buildBriefing(evidence.data.evidences ?? []) : null, [evidence.data]);
  const problems = useDismissed(selected?.id);
  // Line codes and note numbers are labels, not amounts: the page, cards, sums and charts never use them.
  const currentEvidences = useMemo(() => (selected ? readingCells(evidence.data?.evidences) : []), [selected, evidence]);
  // The paragraphs that hold a number, by key: a text number's card shows its sentence.
  const paragraphs = useMemo(() => new Map((selected ? evidence.data?.paragraphs ?? [] : []).map((item) => [item.paragraph_key, item])), [selected, evidence]);
  const swaps = useSwaps({ basePath: selected ? `/api/v1/sessions/${selected.sessionId}/documents/${selected.id}` : "", evidences: currentEvidences, dataKey: evidence.key, focusOn, toast });
  // Checks the reader has not dismissed: the page marks, the cell card and the page rail use these.
  const openChecks = useMemo(() => (briefing?.checks ?? []).filter((check) => check.ok || isOpenProblem(check, problems.dismissed)), [briefing, problems.dismissed]);

  // The page in view stays while a file goes up; a toast says where it goes, and the new report opens when it is in.
  // `project` (from a project's upload button in the sidebar) puts the report there; every other
  // way in (the main button, a drop, the sample) leaves it to reports.uploadTarget.
  const upload = useCallback(async (file, project = null) => {
    if (!file) return;
    unlockSound();
    const target = project ? { many: true, title: project.name } : reports.uploadTarget;
    const busy = toast({ busy: true, group: "upload", text: `Đang tải lên ${file.name}${target?.many ? ` vào ${target.title}` : ""}…` });
    try {
      const document = await reports.upload(file, { projectId: project?.id ?? null, folderId: project?.folderId ?? null });
      if (document) {
        toast({ group: `report-${document.id}`, text: `Đã tải lên ${document.file_name}. Bạn có thể mở tài liệu ngay.` });
        if (document.location_error) toast({ kind: "error", text: document.location_error });
        if (project) projects.loadFolders(project).catch(() => {});
      }
    } catch (error) {
      // A guest at the daily limit can sign in to upload more: the toast offers it and stays longer.
      toast({ kind: "error", group: "upload", text: error.message, action: error.code === "GUEST_UPLOAD_LIMIT" && openSignIn ? { label: "Đăng nhập", onClick: () => openSignIn("login") } : null, life: error.code === "GUEST_UPLOAD_LIMIT" ? 15000 : undefined });
    } finally {
      if (busy) window.setTimeout(() => closeToast(busy), 0);
    }
  }, [reports, toast, closeToast, openSignIn, projects.loadFolders]);

  const useSample = useCallback(async () => {
    unlockSound();
    try {
      const blob = await (await fetch(SAMPLE_URL)).blob();
      await upload(new File([blob], "bao-cao-mau-huong-lua.pdf", { type: "application/pdf" }));
    } catch (error) {
      toast({ kind: "error", text: "Không mở được báo cáo mẫu." });
    }
  }, [upload, toast]);

  // Every way to open the file picker comes through here, for the main upload button (project =
  // null) or a project's own button. Setting the project each time keeps a pick cancelled on a
  // project from sending the next file, picked with the main button, into that project.
  const pickFile = useCallback((project = null) => {
    uploadProject.current = project;
    uploadRef.current?.click();
  }, []);

  const ask = useCallback(async (text) => {
    if (!text.trim() || !selected || activeReply || activePending) return;
    setQuestion("");
    await conversation.ask(text);
  }, [conversation, selected, activeReply, activePending, setQuestion]);

  const onEvidenceSaved = useCallback(async (item, result) => {
    // The saved value shows at once; the full reload follows.
    if (!evidence.update((data) => withSavedRevision(data, item.evidence_key, result))) return;
    evidence.load({ force: true });
    await conversation.reload().catch(() => {});
    const affected = result?.affected_message_ids?.length ?? 0;
    toast({ text: affected ? `Đã lưu · ${affected} câu trả lời cần hỏi lại` : "Đã lưu" });
  }, [conversation, toast, evidence.update, evidence.load]);

  // Re-reading is offered only where the server says it can do it.
  const [canReread, setCanReread] = useState(false);
  useEffect(() => {
    let live = true;
    request("/health").then((health) => { if (live) setCanReread(health?.capabilities?.reextraction?.status === "available"); }).catch(() => {});
    return () => { live = false; };
  }, []);

  // Stop an answer the background worker is still writing.
  const stopAnswer = useCallback(async (reply) => {
    try {
      const done = await conversation.stopReply(reply);
      if (done) toast({ text: "Đã dừng" });
    } catch (error) {
      toast({ kind: "error", text: error.message });
    }
  }, [conversation, toast]);

  // The Settings page's "Tải lên" sends people here with ?upload=1 to add a report.
  // It waits for the reports to load (the upload box does not exist before) and shows the home
  // screen with its drop zone; the file picker opens only while the browser still counts the
  // click as the person's action, since a picker opened by script alone is blocked.
  useEffect(() => {
    if (reports.loading) return;
    const params = new URLSearchParams(window.location.search);
    if (params.get("upload") !== "1") return;
    params.delete("upload");
    window.history.replaceState({}, "", `${window.location.pathname}${params.toString() ? `?${params}` : ""}`);
    reports.select(null);
    if (navigator.userActivation?.isActive !== false) window.setTimeout(() => pickFile(), 0);
  }, [reports.loading]);

  useEffect(() => {
    const onKey = (event) => {
      if (event.defaultPrevented) return;
      const searchShortcut = (event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k";
      if (document.querySelector('[aria-modal="true"]')) {
        // Returning alone leaves Chrome's native Ctrl+K free to take focus from the dialog.
        if (searchShortcut) event.preventDefault();
        return;
      }
      if (searchShortcut) {
        event.preventDefault(); setSidebarOpen(true);
        window.requestAnimationFrame(() => document.querySelector('.rd-side-search input')?.focus()); return;
      }
      if (event.target.closest?.("input, textarea, [contenteditable]")) return;
      if (event.key === "/" && selected) { event.preventDefault(); askRef.current?.focus(); }
      if (event.key === "?") { event.preventDefault(); setHelpOpen(true); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [selected]);

  const confirmReread = () => setConfirm({
    title: "Đọc lại báo cáo này?",
    text: "Các số bạn đã sửa sẽ được giữ lại nếu còn đúng chỗ.",
    confirmLabel: "Đọc lại",
    busyLabel: "Đang đọc lại…",
    onConfirm: () => reports.reextract(selected).then(() => toast({ group: `report-${selected.id}`, text: "Đang đọc lại…" })).catch((error) => toast({ kind: "error", text: error.message })),
  });
  const confirmDelete = (report) => setConfirm({
    title: `Xóa ${report.file_name}?`,
    text: "Tài liệu sẽ được chuyển vào Thùng rác. Bạn có thể khôi phục tài liệu cùng lịch sử câu hỏi khi cần.",
    confirmLabel: "Xóa",
    busyLabel: "Đang xóa…",
    danger: true,
    onConfirm: () => reports.remove(report).then(() => toast({ text: `Đã chuyển ${report.file_name} vào thùng rác.`, action: { label: "Xem", onClick: () => onNavigate?.("/app/trash") } })),
  });
  // One request archives the project and exact active children atomically.
  const confirmDeleteProject = (project) => {
    const items = groupReports(reports.reports, projects.projects).find((group) => group.project.id === project.id)?.reports ?? [];
    setConfirm({
      title: `Đưa dự án ${project.name} vào thùng rác?`,
      text: items.length ? `${items.length} tài liệu và các cuộc trò chuyện trong dự án sẽ được ẩn. Bạn có thể khôi phục cả dự án từ Thùng rác.` : "Dự án sẽ được chuyển vào Thùng rác. Bạn có thể khôi phục khi cần.",
      confirmLabel: "Đưa vào thùng rác", busyLabel: "Đang chuyển…", danger: true,
      onConfirm: async () => {
        await projects.remove(project);
        reports.discardProject(project.id);
        toast({ text: `Đã chuyển ${project.name} vào thùng rác.`, action: { label: "Xem", onClick: () => onNavigate?.("/app/trash") } });
      },
    });
  };
  const sidebarActions = {
    renameReport: setRenaming,
    deleteReport: confirmDelete,
    uploadTo: (project) => pickFile(project),
    renameProject: setRenamingProject,
    deleteProject: confirmDeleteProject,
    loadFolders: projects.loadFolders,
    createFolder: (project, parent = null) => setFolderDialog({ project, parent }),
    editFolder: (project, folder) => setFolderDialog({ project, folder }),
    deleteFolder: (project, folder) => setConfirm({
      title: `Xóa thư mục ${folder.name}?`,
      text: "Các thư mục con cũng được đưa khỏi danh sách. Tài liệu và cuộc trò chuyện được giữ lại tại gốc dự án.",
      confirmLabel: "Xóa thư mục", busyLabel: "Đang xóa…", danger: true,
      onConfirm: async () => { await projects.removeFolder(folder); await reports.reload({ force: true }); toast({ text: "Đã xóa thư mục; tài liệu vẫn được giữ lại" }); },
    }),
    chooseFolder: (report) => setLocating(report),
    createProject: account ? (name) => projects.create(name).then((project) => { toast({ text: `Đã tạo dự án ${project.name}` }); return project; }) : null,
  };
  const menuItems = [
    { label: "Số liệu", onClick: () => setDataOpen(true), disabled: !pdfReady },
    { label: "Đổi tên", onClick: () => setRenaming(selected) },
    (canReread || selected?.can_retry) && { label: "Đọc lại", onClick: confirmReread },
    { label: "Xóa", danger: true, onClick: () => confirmDelete(selected) },
  ];


  const askedQuestions = useMemo(() => new Set([...conversation.notes.map((note) => note.question?.body?.trim()), ...conversation.pending.map((item) => item.question.trim())].filter(Boolean)), [conversation.notes, conversation.pending]);

  const markedPages = useMemo(() => {
    const pages = new Set();
    conversation.notes.forEach((note) => (note.reply?.structured_answer?.evidence ?? []).forEach((item) => item.page && pages.add(item.page)));
    openChecks.filter((check) => !check.ok).forEach((check) => pages.add(check.chip.page));
    return pages;
  }, [conversation.notes, openChecks]);

  if (reports.loading) return <div className="rd-app"><div className="rd-boot" role="status"><span className="rd-spinner large" aria-hidden="true" />Đang tải…</div></div>;
  if (reports.error && !reports.reports.length) return <div className="rd-app"><div className="rd-boot" role="alert"><h1>Không kết nối được</h1><p className="rd-small">{reports.error}</p><button type="button" className="rd-button primary" onClick={() => reports.retry()}>Thử lại</button></div></div>;

  const processing = isProcessing(selected);
  // Only this report's numbers: after switching reports the old list stays in state until the new one loads.
  const evidences = currentEvidences;
  const basePath = selected ? `/api/v1/sessions/${selected.sessionId}/documents/${selected.id}` : "";
  const openCellCard = (key) => {
    const cell = evidences.find((item) => item.evidence_key === key);
    if (!cell) return;
    chartReturn.current = null;
    setSelection([]); setAskingSelection(false); setOpenCell(key);
    // With its unit, as the card shows it: "33 nghìn", not "33".
    focusOn({ page: cell.page_number, boxes: cell.bbox ? [cell.bbox] : [], label: cellName(cell), value: cell.current_numeric_value == null ? (cell.raw_text?.trim() ? `«${cell.raw_text.trim()}»` : "—") : valueWithUnit(cell), raw: cell.current_numeric_value == null ? "" : cell.raw_text, key, unsure: cellUnsure(cell) });
  };
  const selectCells = (keys) => { setSelection(keys); setOpenCell(null); setAskingSelection(false); if (keys.length) setFocus(null); };
  const askAboutSelection = () => {
    setAskingSelection((open) => !open);
    // Suggestions appear above the ask box; move focus there without scrolling the page.
    window.requestAnimationFrame(() => document.querySelector(".rd-asksugs button")?.focus({ preventScroll: true }));
  };
  const selectionQuestionList = selection.length ? selectionQuestions(evidences.filter((item) => selection.includes(item.evidence_key)), evidences) : [];
  const selectionSuggestions = askingSelection ? selectionQuestionList : [];
  const canChart = selection.length > 1 && Boolean(chartData(selection, evidences));
  const drawChart = () => {
    const id = `${Date.now().toString(36)}`;
    // The selected cells of the chart's table, with their names: after a re-read a key may point at another cell, and the names catch that.
    // Cells the chart leaves out (a total, a margin row) stay in, so the chart can still say why they are not drawn.
    const data = chartData(selection, evidences);
    const kept = selection.map((key) => evidences.find((item) => item.evidence_key === key)).filter((cell) => cell?.table_locator?.table_region_key === data.tableKey && cell.page_number === data.page);
    const names = Object.fromEntries(kept.map((cell) => [cell.evidence_key, [cell.table_locator.row_header, cell.table_locator.column_header]]));
    if (charts.length >= MAX_CHARTS) toast({ text: "Đã xóa biểu đồ cũ nhất" });
    changeCharts((list) => [...list, { id, keys: kept.map((cell) => cell.evidence_key), names }].slice(-MAX_CHARTS));
    setSelection([]); setAskingSelection(false);
    // The new card takes focus, so a keyboard user lands on what was made.
    window.requestAnimationFrame(() => window.requestAnimationFrame(() => { const card = document.getElementById(`chart-${id}`); card?.scrollIntoView({ behavior: scrollBehavior(), block: "nearest" }); card?.focus({ preventScroll: true }); card?.classList.add("rd-flash"); }));
  };
  // "Chọn lại các ô trên trang": go to the chart's page, select its cells, and bring the first one into view.
  const showChartCells = (keys) => {
    const here = keys.filter((key) => evidences.some((item) => item.evidence_key === key));
    const cell = evidences.find((item) => item.evidence_key === here[0]);
    if (!cell) return;
    focusOn({ page: cell.page_number, boxes: [], key: null });
    window.requestAnimationFrame(() => selectCells(here));
    // The page may still be drawing: look for the cell for up to a second.
    let tries = 0;
    const reveal = () => {
      const node = document.querySelector(`[data-cell="${CSS.escape(here[0])}"]`);
      if (node) { node.scrollIntoView({ block: "center", inline: "nearest", behavior: scrollBehavior() }); node.focus({ preventScroll: true }); } else if (tries++ < 10) window.setTimeout(reveal, 100);
    };
    window.setTimeout(reveal, 100);
  };
  // A cell opened from a chart bar: closing its card goes back to that bar, not to the page, so the reader keeps their place.
  const openFromChart = (key, chartId) => { openCellCard(key); chartReturn.current = { key, chartId }; };
  const closeCellCard = (how) => {
    setOpenCell(null);
    const back = chartReturn.current;
    chartReturn.current = null;
    if (!how?.byUser || !back) return;
    // Two frames: after the page has put focus on its own cell.
    window.requestAnimationFrame(() => window.requestAnimationFrame(() => {
      const bar = document.querySelector(`#chart-${CSS.escape(back.chartId)} [data-key="${CSS.escape(back.key)}"]`);
      bar?.scrollIntoView({ block: "nearest", behavior: scrollBehavior() });
      bar?.focus({ preventScroll: true });
    }));
  };
  const removeChart = (id) => {
    const at = charts.findIndex((item) => item.id === id);
    const removed = charts[at];
    changeCharts((list) => list.filter((item) => item.id !== id));
    setPeekKey(null);
    toast({ text: "Đã xóa biểu đồ", action: removed && { label: "Hoàn tác", onClick: () => changeCharts((list) => (list.some((item) => item.id === id) ? list : [...list.slice(0, at), removed, ...list.slice(at)])) } });
    window.requestAnimationFrame(() => askRef.current?.focus({ preventScroll: true }));
  };
  // The answer takes focus too, or a keyboard user is left on a card that just closed.
  const gotoAnswer = (id) => { setOpenCell(null); const card = document.getElementById(`note-${id}`); card?.scrollIntoView({ behavior: scrollBehavior(), block: "nearest" }); card?.focus({ preventScroll: true }); card?.classList.remove("rd-flash"); void card?.offsetWidth; card?.classList.add("rd-flash"); };
  const dismissProblem = (check) => {
    problems.dismiss(check.chip.key);
    if (focus?.key === check.chip.key) clearFocus();
    toast({ text: "Đã ẩn", action: { label: "Hoàn tác", onClick: () => problems.undismiss(check.chip.key) } });
    // The button pressed is gone: focus the next one, else "Hiện lại".
    window.requestAnimationFrame(() => (document.querySelector(".rd-alert .rd-dismiss") ?? document.querySelector(".rd-skipped button"))?.focus({ preventScroll: true }));
  };
  const renderCard = (cell, { narrow, onClose }) => <CellCard cell={cell} evidences={evidences} paragraph={paragraphs.get(cell.paragraph_locator?.paragraph_key) ?? null} notes={conversation.notes} checks={openChecks} basePath={basePath} narrow={narrow} onClose={onClose}
    onAsk={(text) => { setOpenCell(null); setQuestion(text); window.requestAnimationFrame(() => askRef.current?.focus()); }}
    onGotoAnswer={gotoAnswer} onDismissCheck={dismissProblem} onGotoCheck={(check) => { const key = openCell; setOpenCell(null); focusOn(check.chip); window.requestAnimationFrame(() => document.querySelector(`[data-cell="${CSS.escape(key)}"]`)?.focus({ preventScroll: true })); }}
    onSaved={onEvidenceSaved} onConflict={() => evidence.load({ force: true })} />;
  return <div className={`rd-app${sidebarOpen ? " side-open" : ""}`}>
    <a className="rd-skip" href="#main-content">Bỏ qua điều hướng</a>
    <Sidebar open={sidebarOpen} onClose={() => setSidebarOpen(false)} reports={reports.reports} uploading={reports.uploading} selected={selected} onOpen={pickReport} onHome={() => pickReport(null)} onNew={() => pickFile()}
      projects={projects.available ? projects.projects : null} projectFolders={projects.foldersByProject} folderStatus={projects.folderStatus} projectError={projects.error} onRetryProjects={projects.reload} actions={user ? sidebarActions : null}
      user={account} guest={isGuest} onSignIn={openSignIn} onSettings={() => onNavigate?.("/app/settings/profile")} onTrash={() => onNavigate?.("/app/trash")} onSignOut={onSignOut}
      theme={preference} onTheme={setPreference} sound={sound} onSound={() => { setSoundEnabled(!sound); setSound(!sound); }} />
    <TopBar selected={selected} sidebarOpen={sidebarOpen} onToggleSidebar={() => setSidebarOpen(true)} onHelp={() => setHelpOpen(true)} menuItems={menuItems} onHome={() => pickReport(null)} user={account} onSignIn={openSignIn} onSettings={() => onNavigate?.("/app/settings/profile")} onSignOut={onSignOut} />
    <input ref={uploadRef} type="file" accept=".pdf,.md,.markdown,.docx,.xlsx,application/pdf,text/markdown,application/vnd.openxmlformats-officedocument.wordprocessingml.document,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" hidden onChange={(event) => { const project = uploadProject.current; uploadProject.current = null; upload(event.target.files?.[0], project); event.target.value = ""; }} />
    {!selected
      ? <Home onFile={upload} onSample={useSample} uploading={reports.uploading} project={reports.uploadTarget?.many ? reports.uploadTarget.title : ""} account={account} onSignIn={openSignIn} reports={reports.reports} onOpen={pickReport} />
      : <div className="rd-main"><ReaderPanels ref={readerPanelsRef} scope={draftKey} busy={Boolean(activeReply || activePending)} document={(selected.source_format ?? "pdf") === "pdf" ? <PdfStage key={draftKey} memory={readerUi} report={selected} focus={focus} onClearFocus={clearFocus} processing={processing} markedPages={markedPages} evidences={evidences}
          openKey={openCell} onOpenCell={openCellCard} onCloseCard={closeCellCard} selection={selection} onSelect={selectCells} renderCard={renderCard}
          checks={openChecks} onDismissCheck={dismissProblem} peekKey={peekKey} onPeek={setPeekKey}
          pick={swaps.pick} onPickHover={swaps.hover} onPickChoose={swaps.choose} onPickCancel={swaps.cancel} onAskSelection={selectionQuestionList.length ? askAboutSelection : null} askingSelection={askingSelection} onChartSelection={canChart ? drawChart : null} />
          : <SourceViewer key={draftKey} memory={readerUi} report={selected} focus={focus} onFocus={focusOn} onClearFocus={clearFocus} processing={processing} />} conversation={<>
          <header className="rd-conversation-head"><span className="rd-conversation-mark"><Icon name="message" size={18} /></span><div><h2>Hỏi tài liệu</h2><p title={selected.file_name}>{selected.file_name}</p></div><span className={`rd-conversation-status${activeReply || activePending ? " busy" : ""}`}>{activeReply || activePending ? "Đang trả lời" : "Theo tài liệu"}</span></header>
          <ConversationViewport key={draftKey} memory={readerUi} entries={timeline} loading={conversation.loading} error={conversation.error} onRetry={conversation.reload} hasMore={conversation.hasMore} loadingOlder={conversation.loadingOlder} olderError={conversation.olderError} onLoadOlder={conversation.loadOlder}>
            {processing && <ReadingCard report={selected} />}
            {selected.extraction_status === "failed" && <FailedCard report={selected} onRetry={canReread || selected.can_retry ? (report) => reports.reextract(report).catch((error) => toast({ kind: "error", text: error.message })) : null} />}
            {pdfReady && <BriefCard brief={brief} briefing={briefing} dismissed={problems.dismissed} onDismiss={dismissProblem} onRestore={problems.restore} activeKey={focus?.key} onFocus={focusOn} onAsk={ask} onRetry={() => overview.load({ force: true, generate: brief.status === "idle" || overview.error?.operation === "generate" })} onOpenData={() => setDataOpen(true)} asked={askedQuestions} collapsed={conversation.notes.length > 0} scanned={briefing?.scanned} />}
            {!conversation.loading && !conversation.error && !timeline.length && !pdfReady && !processing && selected.extraction_status !== "failed" && <section className="rd-chat-empty"><Icon name="message" size={28} /><h2>Bạn muốn tìm hiểu điều gì?</h2><p>Đặt câu hỏi về tài liệu. Mỗi câu trả lời sẽ kèm nguồn dẫn để bạn kiểm tra.</p></section>}
            {timeline.map((entry) => <div className="rd-turn" data-turn-id={entry.id} tabIndex={-1} key={entry.id}>{entry.kind === "pending" ? <PendingCard key={entry.id} item={entry.item} onRetry={(item) => conversation.ask(item.question, item.id)} onDismiss={conversation.dismiss} /> : ((note) => <AnswerCard key={entry.id} note={note} evidences={evidences} activeKey={focus?.key} onFocus={focusOn} onPeek={setPeekKey} onPick={swaps.start} pickBusy={Boolean(swaps.busy)} swap={swaps.swaps[note.id]}
              onUndoSwap={(id) => { swaps.undo(id); window.requestAnimationFrame(() => document.querySelector(`#note-${CSS.escape(id)} .rd-headline-value`)?.focus({ preventScroll: true })); }} onAsk={ask} onOpenData={() => setDataOpen(true)} onStop={stopAnswer} scanned={briefing?.scanned} onEdit={(text) => { setQuestion(text); askRef.current?.focus(); }} />)(entry.note)}</div>)}
            {pdfReady && charts.map((chart) => <ChartCard key={chart.id} chart={chart} evidences={evidences} loading={evidence.loading || !evidence.data} activeKey={openCell ?? focus?.key} onPeek={setPeekKey}
              onOpenCell={openFromChart} onShowCells={showChartCells}
              onChange={(id, patch) => changeCharts((list) => list.map((item) => (item.id === id ? { ...item, ...patch } : item)))} onRemove={removeChart} />)}
            {isGuest && openSignIn && !promptClosed && conversation.notes.some((note) => note.reply?.status === "completed") && <section className="rd-card rd-signin" aria-label="Đăng nhập">
              <p>Đăng nhập để giữ báo cáo này</p>
              <div><button type="button" className="rd-button primary" onClick={() => openSignIn("login")}>Đăng nhập</button><button type="button" className="rd-button" onClick={() => openSignIn("register")}>Đăng ký</button><button type="button" className="rd-button" onClick={closePrompt}>Để sau</button></div>
            </section>}
          </ConversationViewport>
          <AskBox ref={askRef} value={question} onChange={setQuestion} onSubmit={ask} asking={conversation.asking || Boolean(activeReply || activePending)} onStop={activePending ? () => conversation.stop(activePending.id).catch((error) => toast({ kind: "error", text: error.message })) : activeReply ? () => stopAnswer(activeReply) : null} disabled={selected.extraction_status === "failed"} note={processing ? "Bạn có thể nhập câu hỏi trong lúc tài liệu đang được chuẩn bị." : undefined}
            suggestions={selectionSuggestions} suggestionsLabel="Gợi ý" />
        </>} /></div>}
    {pdfReady && <DataPanel key={evidence.scope} open={dataOpen} data={evidence.data} loading={evidence.loading} error={evidence.error} basePath={selected ? "/api/v1/sessions/" + selected.sessionId + "/documents/" + selected.id : ""} onClose={() => setDataOpen(false)} onFocus={focusOn} onSaved={onEvidenceSaved} onReload={() => evidence.load({ force: true })} />}
    {folderDialog && <FolderDialog key={folderDialog.folder?.id ?? `${folderDialog.project.id}:${folderDialog.parent?.id ?? "root"}`} {...folderDialog} folders={projects.foldersByProject[folderDialog.project.id] ?? []}
      onClose={() => setFolderDialog(null)} onSave={async (value) => { await projects.saveFolder(folderDialog.project, value); toast({ text: folderDialog.folder ? "Đã cập nhật thư mục" : "Đã tạo thư mục" }); }} />}
    {locating && projects.projects.find((project) => project.id === locating.projectId) && <DocumentFolderDialog report={locating} project={projects.projects.find((project) => project.id === locating.projectId)} loadFolders={projects.loadFolders}
      onClose={() => setLocating(null)} onSave={async (folderId) => { const updated = await projects.placeDocument(locating, folderId); reports.patchDocument(locating, { folder_id: updated.folder_id, library_version: updated.version }); reports.reload({ force: true }).catch(() => {}); toast({ text: "Đã lưu vị trí tài liệu" }); }} />}
    {renamingProject && <RenameDialog report={renamingProject} title="Đổi tên dự án" suffix="" maxLength={120} initial={renamingProject.name} onClose={() => setRenamingProject(null)} onSave={async (project, name) => { await projects.rename(project, name); toast({ text: "Đã đổi tên dự án" }); }} />}
    {renaming && <RenameDialog report={renaming} onClose={() => setRenaming(null)} onSave={async (report, name) => { await reports.rename(report, name); toast({ text: "Đã đổi tên" }); }} />}
    <ConfirmDialog dialog={confirm} onClose={() => setConfirm(null)} />
    <HelpDialog open={helpOpen} onClose={() => setHelpOpen(false)} />
    <Toasts toasts={toasts} onClose={closeToast} />
    <DropOverlay onFile={upload} />
  </div>;
}
