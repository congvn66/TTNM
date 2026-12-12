/** @vitest-environment jsdom */
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Sidebar } from "./Chrome.jsx";
import { groupReports } from "./useProjects.js";

const projects = [
  { id: "p2", name: "Ngân hàng 2025" },
  { id: "p1", name: "Báo cáo của tôi" },
  { id: "p3", name: "Trống" },
];
const report = (id, name, projectId) => ({ id, file_name: `${name}.pdf`, projectId, extraction_status: "ready", sessionId: "s" });
const reports = [report("r1", "vcb-q3", "p2"), report("r2", "mau", "p1"), report("r3", "cu", null)];

afterEach(() => { cleanup(); localStorage.clear(); });

describe("groupReports", () => {
  it("puts the default project first, keeps empty projects and files unknown ones under the default", () => {
    const groups = groupReports(reports, projects);
    expect(groups.map((group) => group.project.name)).toEqual(["Báo cáo của tôi", "Ngân hàng 2025", "Trống"]);
    expect(groups[0].reports.map((item) => item.id)).toEqual(["r2", "r3"]);
    expect(groups[2].reports).toEqual([]);
  });
});

function renderSidebar(extra = {}) {
  const actions = { renameReport: vi.fn(), deleteReport: vi.fn(), uploadTo: vi.fn(), renameProject: vi.fn(), deleteProject: vi.fn(), moveFolder: vi.fn(), moveReport: vi.fn(), loadFolders: vi.fn().mockResolvedValue([]), createProject: vi.fn().mockResolvedValue({}) };
  render(<Sidebar open reports={reports} selected={null} projects={projects} actions={actions} onOpen={vi.fn()} onClose={vi.fn()} onHome={vi.fn()} onNew={vi.fn()}
    theme="system" onTheme={vi.fn()} sound={false} onSound={vi.fn()} {...extra} />);
  return actions;
}

describe("Sidebar with projects", () => {
  it("shows each project with its reports and folds one away", () => {
    renderSidebar();
    const toggle = screen.getByRole("button", { name: "Ngân hàng 2025" });
    expect(toggle.getAttribute("aria-expanded")).toBe("true");
    expect(screen.getByRole("button", { name: "vcb-q3" })).toBeTruthy();
    fireEvent.click(toggle);
    expect(screen.queryByRole("button", { name: "vcb-q3" })).toBeNull();
    expect(JSON.parse(localStorage.getItem("sourcelens-closed-projects"))).toEqual(["p2"]);
    expect(screen.getByText("Dự án đang trống")).toBeTruthy();
  });

  it("lets the active report's project collapse without changing the selected report", () => {
    renderSidebar({ selected: reports[0] });
    const toggle = screen.getByRole("button", { name: "Ngân hàng 2025" });
    expect(toggle.getAttribute("aria-expanded")).toBe("true");
    fireEvent.click(toggle);
    expect(toggle.getAttribute("aria-expanded")).toBe("false");
    expect(screen.queryByRole("button", { name: "vcb-q3" })).toBeNull();
    expect(toggle.classList.contains("contains-active")).toBe(true);
  });

  it("reorders projects locally, persists after remount and never moves reports", () => {
    const actions = renderSidebar();
    const dataTransfer = { effectAllowed: "", dropEffect: "", types: [], setData(type, value) { this.types = [type]; this.value = value; }, getData() { return this.value; } };
    const row = screen.getByRole("button", { name: "Trống" });
    expect(row.draggable).toBe(true);
    fireEvent.dragStart(row, { dataTransfer });
    const target = screen.getByRole("button", { name: "Báo cáo của tôi" }).closest("[data-project-id]");
    dragAt(target, "dragover", dataTransfer, -10);
    dragAt(target, "drop", dataTransfer, -10);
    expect(projectOrder()).toEqual(["p3", "p1", "p2"]);
    expect(actions.moveReport).not.toHaveBeenCalled();
    expect(actions.moveFolder).not.toHaveBeenCalled();
    cleanup(); renderSidebar();
    expect(projectOrder()).toEqual(["p3", "p1", "p2"]);
  });

  it("flattens legacy folders, allows document ordering and does not expose membership moves", () => {
    renderSidebar({ projectFolders: { p2: [{ id: "f1", parent_id: null, name: "Tài chính" }] } });
    expect(screen.getByRole("button", { name: "vcb-q3" }).getAttribute("aria-description")).toContain("Kéo để sắp xếp");
    expect(screen.queryByLabelText("Thư mục Tài chính")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Tùy chọn vcb-q3.pdf" }));
    expect(screen.queryByRole("menuitem", { name: /Chuyển/ })).toBeNull();
  });

  it("accepts empty space below the last project without needing another project below it", () => {
    renderSidebar();
    mockProjectBoxes();
    const row = screen.getByRole("button", { name: "Báo cáo của tôi" });
    const wasOpen = row.getAttribute("aria-expanded");
    const dataTransfer = transfer();
    fireEvent.dragStart(row, { dataTransfer });
    const space = screen.getByRole("region", { name: "Danh sách dự án" });
    dragAt(space, "dragover", dataTransfer, 400);
    expect(document.querySelector('[data-project-id="p3"]')?.classList.contains("drop-after")).toBe(true);
    dragAt(space, "drop", dataTransfer, 400);
    fireEvent.dragEnd(row, { dataTransfer });
    fireEvent.click(row);
    expect(row.getAttribute("aria-expanded")).toBe(wasOpen);
    expect(projectOrder()).toEqual(["p2", "p3", "p1"]);
  });

  it("accepts the blank gap between projects and the space above the first project", () => {
    renderSidebar();
    mockProjectBoxes();
    const row = screen.getByRole("button", { name: "Trống" });
    const dataTransfer = transfer();
    const space = screen.getByRole("region", { name: "Danh sách dự án" });
    fireEvent.dragStart(row, { dataTransfer });
    dragAt(space, "drop", dataTransfer, 70);
    expect(projectOrder()).toEqual(["p1", "p3", "p2"]);
    mockProjectBoxes();
    fireEvent.dragStart(row, { dataTransfer });
    dragAt(space, "drop", dataTransfer, -30);
    expect(projectOrder()).toEqual(["p3", "p1", "p2"]);
  });

  it("pins projects above the others and allows unpinning without changing membership", () => {
    renderSidebar();
    fireEvent.click(screen.getByRole("button", { name: "Tùy chọn dự án Trống" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Ghim dự án" }));
    expect(projectOrder()[0]).toBe("p3");
    expect(screen.getByTitle("Đã ghim")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Tùy chọn dự án Trống" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Bỏ ghim dự án" }));
    expect(screen.queryByTitle("Đã ghim")).toBeNull();
    expect(projectOrder()).toEqual(["p1", "p2", "p3"]);
  });

  it("offers keyboard-friendly ordering and isolates preferences by account", () => {
    renderSidebar({ user: { id: "alice", email: "alice@example.test" } });
    fireEvent.click(screen.getByRole("button", { name: "Tùy chọn dự án Trống" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Đưa lên" }));
    expect(projectOrder()).toEqual(["p1", "p3", "p2"]);
    cleanup(); renderSidebar({ user: { id: "bob", email: "bob@example.test" } });
    expect(projectOrder()).toEqual(["p1", "p2", "p3"]);
    cleanup(); renderSidebar({ user: { id: "alice", email: "alice@example.test" } });
    expect(projectOrder()).toEqual(["p1", "p3", "p2"]);
  });

  it("ignores malformed saved layout and external file drops", () => {
    localStorage.setItem("sourcelens-project-layout:guest", "invalid json");
    renderSidebar();
    const target = screen.getByRole("button", { name: "Trống" }).closest("[data-project-id]");
    fireEvent.drop(target, { dataTransfer: { types: ["Files"] } });
    expect(projectOrder()).toEqual(["p1", "p2", "p3"]);
  });

  it("keeps keyboard focus on the moved project and respects the pinned boundary", () => {
    renderSidebar();
    const grip = screen.getByRole("button", { name: "Đổi vị trí Trống" });
    grip.focus();
    fireEvent.keyDown(grip, { key: "ArrowUp" });
    expect(projectOrder()).toEqual(["p1", "p3", "p2"]);
    expect(document.activeElement).toBe(grip);
    fireEvent.click(screen.getByRole("button", { name: "Tùy chọn dự án Trống" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Ghim dự án" }));
    fireEvent.keyDown(grip, { key: "ArrowDown" });
    expect(projectOrder()[0]).toBe("p3");
  });

  it("cancels project dragging without modifying the order", () => {
    renderSidebar();
    const grip = screen.getByRole("button", { name: "Đổi vị trí Trống" });
    const dataTransfer = { types: [], setData(type) { this.types = [type]; } };
    fireEvent.dragStart(grip, { dataTransfer });
    fireEvent.dragOver(screen.getByRole("button", { name: "Báo cáo của tôi" }).closest("[data-project-id]"), { dataTransfer, clientY: -10 });
    fireEvent.dragEnd(grip, { dataTransfer });
    expect(projectOrder()).toEqual(["p1", "p2", "p3"]);
    expect(document.querySelector(".drop-before, .drop-after, .is-dragging")).toBeNull();
  });

  it("creates a project from the field under the heading", async () => {
    const actions = renderSidebar();
    fireEvent.click(screen.getByRole("button", { name: "Dự án mới" }));
    const field = screen.getByRole("textbox", { name: "Tên dự án mới" });
    fireEvent.change(field, { target: { value: "Chứng khoán" } });
    fireEvent.submit(field.closest("form"));
    await waitFor(() => expect(actions.createProject).toHaveBeenCalledWith("Chứng khoán"));
  });

  it("offers upload, rename and delete on a project", () => {
    const actions = renderSidebar();
    fireEvent.click(screen.getByRole("button", { name: "Tải lên vào Ngân hàng 2025" }));
    expect(actions.uploadTo).toHaveBeenCalledWith(projects[0]);
    fireEvent.click(screen.getByRole("button", { name: "Tùy chọn dự án Ngân hàng 2025" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Đổi tên" }));
    expect(actions.renameProject).toHaveBeenCalledWith(projects[0]);
    fireEvent.click(screen.getByRole("button", { name: "Tùy chọn dự án Ngân hàng 2025" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Xóa" }));
    expect(actions.deleteProject).toHaveBeenCalled();
  });

  it("keeps the default project's name while allowing pinning and ordering", () => {
    const actions = renderSidebar();
    fireEvent.click(screen.getByRole("button", { name: "T\u1ea3i l\u00ean v\u00e0o B\u00e1o c\u00e1o c\u1ee7a t\u00f4i" }));
    expect(actions.uploadTo).toHaveBeenCalledWith(projects[1]);
    fireEvent.click(screen.getByRole("button", { name: "T\u00f9y ch\u1ecdn d\u1ef1 \u00e1n B\u00e1o c\u00e1o c\u1ee7a t\u00f4i" }));
    expect(screen.getByRole("menuitem", { name: "Ghim d\u1ef1 \u00e1n" })).toBeTruthy();
    expect(screen.getByRole("menuitem", { name: "\u0110\u01b0a l\u00ean" })).toBeTruthy();
    expect(screen.getByRole("menuitem", { name: "\u0110\u01b0a xu\u1ed1ng" })).toBeTruthy();
    expect(screen.queryByRole("menuitem", { name: "\u0110\u1ed5i t\u00ean" })).toBeNull();
    expect(screen.queryByRole("menuitem", { name: "X\u00f3a" })).toBeNull();
  });

  it("renames and deletes a report from its menu", () => {
    const actions = renderSidebar();
    fireEvent.click(screen.getByRole("button", { name: "Tùy chọn vcb-q3.pdf" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Đổi tên" }));
    expect(actions.renameReport).toHaveBeenCalledWith(reports[0]);
    fireEvent.click(screen.getByRole("button", { name: "Tùy chọn vcb-q3.pdf" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Xóa" }));
    expect(actions.deleteReport).toHaveBeenCalledWith(reports[0]);
  });

  it("closes a report's menu when the list scrolls, so it never sits beside another row", () => {
    renderSidebar();
    fireEvent.click(screen.getByRole("button", { name: "Tùy chọn vcb-q3.pdf" }));
    expect(screen.getByRole("menu")).toBeTruthy();
    fireEvent.scroll(document.querySelector(".rd-side-list"));
    expect(screen.queryByRole("menu")).toBeNull();
  });

  it("folds the project of the open report when its chevron is clicked", () => {
    renderSidebar({ selected: reports[0] });
    const toggle = screen.getByRole("button", { name: "Ngân hàng 2025" });
    expect(toggle.getAttribute("aria-expanded")).toBe("true");
    fireEvent.click(toggle);
    expect(toggle.getAttribute("aria-expanded")).toBe("false");
    expect(screen.queryByRole("button", { name: "vcb-q3" })).toBeNull();
  });

  it("opens a folded project when one of its reports is opened", () => {
    localStorage.setItem("sourcelens-closed-projects", JSON.stringify(["p2"]));
    const { rerender } = render(<Sidebar open reports={reports} selected={null} projects={projects} actions={null} onOpen={vi.fn()} onClose={vi.fn()} onHome={vi.fn()} onNew={vi.fn()} theme="system" onTheme={vi.fn()} sound={false} onSound={vi.fn()} />);
    // Folded, the button also shows the report count ("Ngân hàng 2025 1").
    expect(screen.getByRole("button", { name: /^Ngân hàng 2025/ }).getAttribute("aria-expanded")).toBe("false");
    rerender(<Sidebar open reports={reports} selected={reports[0]} projects={projects} actions={null} onOpen={vi.fn()} onClose={vi.fn()} onHome={vi.fn()} onNew={vi.fn()} theme="system" onTheme={vi.fn()} sound={false} onSound={vi.fn()} />);
    expect(screen.getByRole("button", { name: "Ngân hàng 2025" }).getAttribute("aria-expanded")).toBe("true");
    expect(JSON.parse(localStorage.getItem("sourcelens-closed-projects"))).toEqual([]);
  });

  it("closes the new-project field, instead of crashing, when the person signs out with it open", () => {
    const props = { open: true, reports, selected: null, projects, onOpen: vi.fn(), onClose: vi.fn(), onHome: vi.fn(), onNew: vi.fn(), theme: "system", onTheme: vi.fn(), sound: false, onSound: vi.fn() };
    const actions = { renameReport: vi.fn(), deleteReport: vi.fn(), uploadTo: vi.fn(), renameProject: vi.fn(), deleteProject: vi.fn(), createProject: vi.fn() };
    const { rerender } = render(<Sidebar {...props} actions={actions} />);
    fireEvent.click(screen.getByRole("button", { name: "Dự án mới" }));
    fireEvent.change(screen.getByRole("textbox", { name: "Tên dự án mới" }), { target: { value: "Đang gõ" } });
    rerender(<Sidebar {...props} actions={null} />);
    expect(screen.queryByRole("textbox", { name: "Tên dự án mới" })).toBeNull();
    rerender(<Sidebar {...props} actions={actions} />);
    expect(screen.queryByRole("textbox", { name: "Tên dự án mới" })).toBeNull();
  });

  it("is one plain list where the server keeps no projects", () => {
    renderSidebar({ projects: null, actions: null });
    expect(screen.getByText("Báo cáo")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Dự án mới" })).toBeNull();
    expect(screen.getByRole("button", { name: "cu" })).toBeTruthy();
  });
});

function projectOrder() {
  return [...document.querySelectorAll("[data-project-id]")].map((node) => node.dataset.projectId);
}

function transfer() {
  return { types: [], setData(type) { this.types = [type]; } };
}

function dragAt(target, type, dataTransfer, clientY) {
  // jsdom has no native DragEvent; give the event real pointer coordinates.
  const event = new Event(type, { bubbles: true, cancelable: true });
  Object.defineProperties(event, { dataTransfer: { value: dataTransfer }, clientY: { value: clientY } });
  fireEvent(target, event);
}

function mockProjectBoxes() {
  [...document.querySelectorAll("[data-project-id]")].forEach((node, index) => {
    node.getBoundingClientRect = () => ({ top: index * 100, bottom: index * 100 + 60, height: 60 });
  });
}
