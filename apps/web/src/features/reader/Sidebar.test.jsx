/** @vitest-environment jsdom */
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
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

  it("offers upload, rename and delete on a project, but no delete on the default one", () => {
    const actions = renderSidebar();
    fireEvent.click(screen.getByRole("button", { name: "Tải lên vào Ngân hàng 2025" }));
    expect(actions.uploadTo).toHaveBeenCalledWith(projects[0]);
    fireEvent.click(screen.getByRole("button", { name: "Tùy chọn dự án Ngân hàng 2025" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Xóa" }));
    expect(actions.deleteProject).toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Tùy chọn dự án Báo cáo của tôi" }));
    const menu = screen.getByRole("menu");
    expect(within(menu).queryByRole("menuitem", { name: "Xóa" })).toBeNull();
    expect(within(menu).getByRole("menuitem", { name: "Đổi tên" })).toBeTruthy();
  });

  it("renames and deletes a report from its menu", () => {
    const actions = renderSidebar();
    fireEvent.click(screen.getByRole("button", { name: "Tùy chọn vcb-q3.pdf" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Đổi tên" }));
    expect(actions.renameReport).toHaveBeenCalledWith(reports[0]);
  });

  it("is one plain list where the server keeps no projects", () => {
    renderSidebar({ projects: null, actions: null });
    expect(screen.getByText("Báo cáo")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Dự án mới" })).toBeNull();
    expect(screen.getByRole("button", { name: "cu" })).toBeTruthy();
  });
});
