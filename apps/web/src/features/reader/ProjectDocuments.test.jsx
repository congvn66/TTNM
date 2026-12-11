/** @vitest-environment jsdom */
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { Sidebar } from "./Chrome.jsx";

const file = (id, projectId = "p1", extra = {}) => ({
  id,
  projectId,
  sessionId: `chat-${id}`,
  file_name: `${id}.pdf`,
  extraction_status: "ready",
  ...extra,
});
const files = [
  file("A", "p1", { folder_id: "legacy-child" }),
  file("B"),
  file("C"),
  file("Other", "p2"),
];
const projects = [
  { id: "p1", name: "Dự án Một" },
  { id: "p2", name: "Dự án Hai" },
];
function mount(extra = {}) {
  const actions = {
    renameReport: vi.fn(),
    deleteReport: vi.fn(),
    uploadTo: vi.fn(),
    loadFolders: vi.fn(),
    createFolder: vi.fn(),
    moveReport: vi.fn(),
  };
  const props = {
    reports: files,
    projects,
    open: true,
    selected: files[0],
    actions,
    onOpen: vi.fn(),
    onClose: vi.fn(),
    onHome: vi.fn(),
    onNew: vi.fn(),
    onTheme: vi.fn(),
    onSound: vi.fn(),
    theme: "light",
    ...extra,
  };
  return { ...render(<Sidebar {...props} />), props, actions };
}
const order = (project = "p1") =>
  [
    ...document.querySelectorAll(
      `[data-project-id="${project}"] [data-report-id]`,
    ),
  ].map((node) => node.dataset.reportId);
const menu = (id) =>
  fireEvent.click(screen.getByRole("button", { name: `Tùy chọn ${id}.pdf` }));
function boxes() {
  [
    ...document.querySelectorAll('[data-project-id="p1"] [data-report-id]'),
  ].forEach((node, index) => {
    node.getBoundingClientRect = () => ({
      top: index * 40,
      bottom: (index + 1) * 40,
      left: 0,
      right: 240,
      width: 240,
      height: 40,
      x: 0,
      y: index * 40,
    });
  });
  document.querySelector(
    '[data-project-id="p1"] .rd-document-list',
  ).getBoundingClientRect = () => ({
    top: 0,
    bottom: 150,
    left: 0,
    right: 240,
    width: 240,
    height: 150,
    x: 0,
    y: 0,
  });
}
function mouseStart(row, y = 20) {
  fireEvent.mouseDown(row, { button: 0, clientX: 80, clientY: y });
  fireEvent.mouseMove(document, { clientX: 80, clientY: y + 8 });
}
function mouseTo(y) {
  fireEvent.mouseMove(document, { clientX: 80, clientY: y });
}
function mouseEnd() {
  fireEvent.mouseUp(document);
}
afterEach(async () => {
  cleanup();
  localStorage.clear();
  vi.restoreAllMocks();
  // dnd-kit retains its document click guard for 50 ms after a sensor ends.
  // Wait for that documented lifecycle cleanup so it cannot swallow the next test's click.
  await new Promise((resolve) => setTimeout(resolve, 60));
});

it("shows nested legacy documents exactly once without rendering or loading folders", () => {
  const { actions } = mount({
    projectFolders: { p1: [{ id: "legacy-child", name: "Cũ" }] },
  });
  expect(order()).toEqual(["A", "B", "C"]);
  expect(screen.queryByLabelText("Thư mục Cũ")).toBeNull();
  expect(actions.loadFolders).not.toHaveBeenCalled();
  fireEvent.click(
    screen.getByRole("button", { name: "Tùy chọn dự án Dự án Một" }),
  );
  expect(screen.queryByRole("menuitem", { name: /Thư mục/ })).toBeNull();
});

it("moves a file via its menu and persists after unmount without changing membership or chat", () => {
  const original = JSON.stringify(files);
  mount();
  menu("C");
  fireEvent.click(screen.getByRole("menuitem", { name: "Đưa lên" }));
  expect(order()).toEqual(["A", "C", "B"]);
  cleanup();
  mount();
  expect(order()).toEqual(["A", "C", "B"]);
  expect(JSON.stringify(files)).toBe(original);
});

it("keeps focus and selection on Alt+Arrow movement, with disabled boundary actions", () => {
  const { props } = mount();
  const row = screen.getByRole("button", { name: "A" });
  row.focus();
  fireEvent.keyDown(row, { key: "ArrowDown", altKey: true });
  expect(order()).toEqual(["B", "A", "C"]);
  expect(document.activeElement).toBe(row);
  expect(row.getAttribute("aria-current")).toBe("page");
  expect(props.onOpen).not.toHaveBeenCalled();
  menu("B");
  expect(screen.getByRole("menuitem", { name: "Đưa lên" }).disabled).toBe(true);
});

it("sorts with the mouse sensor, including the space after the last row, without opening a file", async () => {
  const { props } = mount();
  boxes();
  const row = screen.getByRole("button", { name: "A" });
  mouseStart(row);
  mouseTo(140);
  mouseEnd();
  expect(order()).toEqual(["B", "C", "A"]);
  fireEvent.click(row);
  expect(props.onOpen).not.toHaveBeenCalled();
});

it("cancels with Escape and rejects a drop outside the project's bounds", () => {
  const { actions } = mount();
  boxes();
  const row = screen.getByRole("button", { name: "A" });
  mouseStart(row);
  mouseTo(100);
  fireEvent.keyDown(document, { key: "Escape", code: "Escape" });
  expect(order()).toEqual(["A", "B", "C"]);
  mouseStart(row);
  mouseTo(700);
  mouseEnd();
  expect(order()).toEqual(["A", "B", "C"]);
  expect(order("p2")).toEqual(["Other"]);
  expect(actions.moveReport).not.toHaveBeenCalled();
});

it("preserves hidden files when sorting search results and retains the order after clearing search", () => {
  mount({ reports: [file("Match A"), file("Hidden"), file("Match B")] });
  fireEvent.change(screen.getByRole("textbox", { name: "Tìm báo cáo" }), {
    target: { value: "Match" },
  });
  menu("Match B");
  fireEvent.click(screen.getByRole("menuitem", { name: "Đưa lên" }));
  fireEvent.click(screen.getByRole("button", { name: "Xóa tìm kiếm" }));
  expect(order()).toEqual(["Match B", "Match A", "Hidden"]);
});

it("isolates order by account and project while accepting newly uploaded and removed files", () => {
  const { rerender, props } = mount({ user: { id: "alice" } });
  menu("C");
  fireEvent.click(screen.getByRole("menuitem", { name: "Đưa lên" }));
  rerender(<Sidebar {...props} user={{ id: "bob" }} />);
  expect(order()).toEqual(["A", "B", "C"]);
  rerender(
    <Sidebar
      {...props}
      user={{ id: "alice" }}
      reports={[file("A"), file("C"), file("New"), file("Other", "p2")]}
    />,
  );
  expect(order()).toEqual(["A", "C", "New"]);
  expect(order("p2")).toEqual(["Other"]);
});

it("survives malformed or unavailable local storage", () => {
  localStorage.setItem("sourcelens-document-order:guest:p1", "{bad json");
  mount();
  expect(order()).toEqual(["A", "B", "C"]);
  vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
    throw new Error("QuotaExceeded");
  });
  menu("C");
  fireEvent.click(screen.getByRole("menuitem", { name: "Đưa lên" }));
  expect(order()).toEqual(["A", "C", "B"]);
});

it("keeps an ordinary click or tiny pointer movement as navigation", () => {
  const { props } = mount();
  boxes();
  const row = screen.getByRole("button", { name: "A" });
  fireEvent.mouseDown(row, { button: 0, clientX: 80, clientY: 20 });
  mouseTo(23);
  mouseEnd();
  fireEvent.click(row);
  expect(order()).toEqual(["A", "B", "C"]);
  expect(props.onOpen).toHaveBeenCalledWith("A");
});
