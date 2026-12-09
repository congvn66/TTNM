/** @vitest-environment jsdom */
import { afterEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { AccountMenu } from "./Chrome.jsx";
afterEach(cleanup);

it("opens the top profile menu with focus, supports arrows and restores focus on Escape", async () => {
  render(<AccountMenu top user={{ display_name: "Minh An" }} onSettings={vi.fn()} onSignOut={vi.fn()} />);
  const opener = screen.getByRole("button", { name: "Tài khoản Minh An" });
  fireEvent.click(opener);
  const settings = screen.getByRole("menuitem", { name: "Cài đặt" });
  await waitFor(() => expect(document.activeElement).toBe(settings));
  fireEvent.keyDown(settings, { key: "ArrowDown" });
  expect(document.activeElement).toBe(screen.getByRole("menuitem", { name: "Đăng xuất" }));
  fireEvent.keyDown(document.activeElement, { key: "Escape" });
  expect(screen.queryByRole("menu")).toBeNull();
  expect(document.activeElement).toBe(opener);
});

it("routes account actions once and closes the menu", () => {
  const settings = vi.fn(), signOut = vi.fn();
  render(<AccountMenu top user={{ display_name: "Minh An" }} onSettings={settings} onSignOut={signOut} />);
  fireEvent.click(screen.getByRole("button", { name: "Tài khoản Minh An" }));
  fireEvent.click(screen.getByRole("menuitem", { name: "Cài đặt" }));
  expect(settings).toHaveBeenCalledTimes(1); expect(screen.queryByRole("menu")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Tài khoản Minh An" }));
  fireEvent.click(screen.getByRole("menuitem", { name: "Đăng xuất" }));
  expect(signOut).toHaveBeenCalledTimes(1); expect(screen.queryByRole("menu")).toBeNull();
});
