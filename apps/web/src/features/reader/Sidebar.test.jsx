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
  const actions = { renameReport: vi.fn(), deleteReport: vi.fn(), uploadTo: vi.fn(), renameProject: vi.fn(), deleteProject: vi.fn(), createProject: vi.fn().mockResolvedValue({}) };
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
    expect(screen.getByText("Chưa có báo cáo")).toBeTruthy();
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

  it("keeps the default project's name: it takes uploads but has no rename or delete", () => {
    // The server finds the default project by name: renamed, a new empty one appeared and the
    // old one, with every report, offered "Xóa".
    const actions = renderSidebar();
    fireEvent.click(screen.getByRole("button", { name: "Tải lên vào Báo cáo của tôi" }));
    expect(actions.uploadTo).toHaveBeenCalledWith(projects[1]);
    expect(screen.queryByRole("button", { name: "Tùy chọn dự án Báo cáo của tôi" })).toBeNull();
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
