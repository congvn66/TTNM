/** @vitest-environment jsdom */
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { QuestionNavigator, questionIndexAt, QUESTION_PREVIEW_DELAY } from "./QuestionNavigator.jsx";
const questions = [
  { id: "q1", text: "Doanh thu quý này tăng bao nhiêu?" },
  { id: "q2", text: "So sánh với cùng kỳ năm trước" },
  { id: "q3", text: "Nhận xét trên biểu đồ 2" },
];
const setup = (items = questions, select = vi.fn()) => {
  const rendered = render(<QuestionNavigator questions={items} activeId={items[0]?.id} controls="chat" onSelect={select} />);
  const rail = screen.getByRole("slider", { name: "Đi đến câu hỏi" });
  rail.getBoundingClientRect = () => ({ top: 100, height: 224, bottom: 324 });
  return { rail, select, ...rendered };
};
beforeEach(() => { vi.useFakeTimers(); vi.stubGlobal("PointerEvent", MouseEvent); });
afterEach(() => { cleanup(); vi.useRealTimers(); vi.unstubAllGlobals(); });
it("maps the full rail to question positions, with safe endpoints and a single question", () => {
  expect(questionIndexAt(-100, 100, 224, 3)).toBe(0);
  expect(questionIndexAt(212, 100, 224, 3)).toBe(1);
  expect(questionIndexAt(900, 100, 224, 3)).toBe(2);
  expect(questionIndexAt(900, 100, 0, 1)).toBe(0);
});
it("reveals the hovered question after 350 ms and updates the preview without repeated delay", () => {
  const { rail } = setup();
  fireEvent.pointerEnter(rail, { clientY: 212 });
  act(() => vi.advanceTimersByTime(QUESTION_PREVIEW_DELAY - 1));
  expect(screen.queryByRole("tooltip")).toBeNull();
  act(() => vi.advanceTimersByTime(1));
  expect(screen.getByRole("tooltip").textContent).toContain(questions[1].text);
  fireEvent.pointerMove(rail, { clientY: 312 });
  expect(screen.getByRole("tooltip").textContent).toContain(questions[2].text);
});
it("a brief pass does not leave a delayed tooltip behind", () => {
  const { rail } = setup();
  fireEvent.pointerEnter(rail, { clientY: 212 });
  fireEvent.pointerLeave(rail);
  act(() => vi.advanceTimersByTime(1000));
  expect(screen.queryByRole("tooltip")).toBeNull();
});
it("allows the pointer to enter the preview without closing it", () => {
  const { rail } = setup();
  fireEvent.pointerEnter(rail, { clientY: 212 });
  act(() => vi.advanceTimersByTime(400));
  const popup = screen.getByRole("tooltip");
  fireEvent.pointerLeave(rail); fireEvent.pointerEnter(popup);
  act(() => vi.advanceTimersByTime(200));
  expect(screen.getByRole("tooltip")).toBe(popup);
  fireEvent.pointerLeave(popup);
  act(() => vi.advanceTimersByTime(200));
  expect(screen.queryByRole("tooltip")).toBeNull();
});
it("clicking and dragging select question anchors rather than arbitrary scroll percentages", () => {
  const { rail, select } = setup();
  fireEvent.pointerDown(rail, { clientY: 112, button: 0 });
  fireEvent.pointerMove(rail, { clientY: 212 });
  fireEvent.pointerUp(rail, { clientY: 312, button: 0 });
  expect(select.mock.calls.map(([id]) => id)).toEqual(["q2", "q3"]);
});
it("keyboard navigation previews immediately, can enter a question, and Escape dismisses", () => {
  const { rail, select } = setup();
  act(() => rail.focus());
  expect(screen.getByRole("tooltip")).toBeTruthy();
  fireEvent.keyDown(rail, { key: "ArrowDown" });
  expect(select).toHaveBeenLastCalledWith("q2", { focus: false });
  fireEvent.keyDown(rail, { key: "End" });
  fireEvent.keyDown(rail, { key: "Enter" });
  expect(select).toHaveBeenLastCalledWith("q3", { focus: true });
  fireEvent.keyDown(rail, { key: "Escape" });
  expect(screen.queryByRole("tooltip")).toBeNull();
  fireEvent.keyDown(rail, { key: "Home" });
  expect(select).toHaveBeenLastCalledWith("q1", { focus: false });
});
it("navigates 1001 questions through one target without rendering 1001 overlapping buttons", () => {
  const items = Array.from({ length: 1001 }, (_, i) => ({ id: `q-${i}`, text: `Câu ${i + 1}` }));
  const { rail, select } = setup(items);
  expect(screen.getAllByRole("slider")).toHaveLength(1);
  expect(rail.getAttribute("aria-valuemax")).toBe("1001");
  expect(rail.querySelectorAll("i").length).toBeLessThan(60);
  fireEvent.pointerDown(rail, { clientY: 212 });
  fireEvent.pointerUp(rail, { clientY: 212 });
  expect(select).toHaveBeenLastCalledWith("q-500", { focus: false });
});
it("keeps the same question preview when older questions are prepended", () => {
  const { rail, rerender } = setup();
  act(() => rail.focus());
  rerender(<QuestionNavigator questions={[{ id: "old", text: "Câu cũ" }, ...questions]} activeId="q1" controls="chat" onSelect={vi.fn()} />);
  expect(screen.getByRole("tooltip").textContent).toContain(questions[0].text);
  expect(rail.getAttribute("aria-valuenow")).toBe("2");
});
it("clears pending preview timers on unmount", () => {
  const { rail, unmount } = setup();
  fireEvent.pointerEnter(rail, { clientY: 212 }); unmount();
  expect(vi.getTimerCount()).toBe(0);
});

it("Escape dismisses a hover preview even when focus stayed elsewhere", () => {
  const { rail } = setup();
  fireEvent.pointerEnter(rail, { clientY: 212 });
  act(() => vi.advanceTimersByTime(400));
  expect(screen.getByRole("tooltip")).toBeTruthy();
  fireEvent.keyDown(document.body, { key: "Escape" });
  expect(screen.queryByRole("tooltip")).toBeNull();
});

it("bounds the preview to a short conversation area instead of covering the composer", () => {
  let measure;
  vi.stubGlobal("ResizeObserver", class { constructor(callback) { measure = callback; } observe() {} disconnect() {} });
  const { rail } = setup();
  rail.getBoundingClientRect = () => ({ top: 100, height: 60, bottom: 160 });
  act(() => measure());
  fireEvent.focus(rail);
  const tip = screen.getByRole("tooltip");
  expect(tip.style.maxHeight).toBe("60px");
  expect(tip.classList.contains("very-compact")).toBe(true);
});
