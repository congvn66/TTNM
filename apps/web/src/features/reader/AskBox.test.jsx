/** @vitest-environment jsdom */
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useState } from "react";
import { afterEach, expect, it, vi } from "vitest";
import { AskBox } from "./AskBox.jsx";

afterEach(cleanup);


it("sends with Enter", () => {
  const onSubmit = vi.fn();
  render(<AskBox value="Doanh thu quý 1?" onChange={() => {}} onSubmit={onSubmit} />);
  fireEvent.keyDown(screen.getByLabelText("Câu hỏi về báo cáo"), { key: "Enter" });
  expect(onSubmit).toHaveBeenCalledWith("Doanh thu quý 1?");
});

it("waits for the input method to commit the last word before sending", async () => {
  const onSubmit = vi.fn();
  function Box() {
    const [value, setValue] = useState("xuất khẩ");
    return <AskBox value={value} onChange={setValue} onSubmit={(text) => { onSubmit(text); setValue(""); }} />;
  }
  render(<Box />);
  const box = screen.getByLabelText("Câu hỏi về báo cáo");
  fireEvent.keyDown(box, { key: "Enter", isComposing: true });
  expect(onSubmit).not.toHaveBeenCalled();
  fireEvent.change(box, { target: { value: "xuất khẩu" } });
  fireEvent.compositionEnd(box);
  await waitFor(() => expect(onSubmit).toHaveBeenCalledWith("xuất khẩu"));
  expect(box.value).toBe("");
});

it("keeps Shift+Enter for a new line", () => {
  const onSubmit = vi.fn();
  render(<AskBox value="a" onChange={() => {}} onSubmit={onSubmit} />);
  fireEvent.keyDown(screen.getByLabelText("Câu hỏi về báo cáo"), { key: "Enter", shiftKey: true });
  expect(onSubmit).not.toHaveBeenCalled();
});


it("offers an immediate stop control while keeping the next draft editable", () => {
  const stop = vi.fn(); const submit = vi.fn();
  render(<AskBox value="Câu hỏi tiếp theo" asking onChange={vi.fn()} onSubmit={submit} onStop={stop} />);
  const input = screen.getByLabelText("Câu hỏi về báo cáo");
  expect(input.disabled).toBe(false);
  fireEvent.keyDown(input, { key: "Enter" });
  expect(submit).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Dừng trả lời" }));
  expect(stop).toHaveBeenCalledOnce();
});

it("keeps an oversized draft and explains the API limit before sending", () => {
  const submit = vi.fn(); const value = "a".repeat(2001);
  render(<AskBox value={value} onChange={vi.fn()} onSubmit={submit} />);
  const input = screen.getByLabelText("Câu hỏi về báo cáo");
  expect(input.value).toBe(value); expect(input.getAttribute("aria-invalid")).toBe("true");
  expect(screen.getByRole("alert").textContent).toContain("2.000");
  fireEvent.keyDown(input, { key: "Enter" }); expect(submit).not.toHaveBeenCalled();
  expect(screen.getByRole("button", { name: "Gửi" }).disabled).toBe(true);
});
it("counts Unicode code points like the backend and accepts the exact boundary", () => {
  const submit = vi.fn(); const value = "😀".repeat(2000);
  render(<AskBox value={value} onChange={vi.fn()} onSubmit={submit} />);
  expect(screen.queryByRole("alert")).toBeNull();
  fireEvent.keyDown(screen.getByLabelText("Câu hỏi về báo cáo"), { key: "Enter" });
  expect(submit).toHaveBeenCalledWith(value);
});
