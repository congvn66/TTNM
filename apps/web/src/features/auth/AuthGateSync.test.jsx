/** @vitest-environment jsdom */
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import AuthGate from "./AuthGate.jsx";
const alice = { id: "alice", display_name: "Alice", is_guest: false };
const bob = { id: "bob", display_name: "Bob", is_guest: false };
let channels;
const response = (body, status = 200) => ({ ok: status < 400, status, headers: new Headers(), json: async () => body });
function sendIdentity(nonce) { for (const channel of channels) if (!channel.closed) channel.onmessage?.({ data: { type: "identity", nonce, reload: true } }); }
function Scene({ user, signOut, openSignIn }) {
  return <><p>Reader {user?.display_name ?? "Khách"}</p><button onClick={() => openSignIn()}>Open sign-in</button><button onClick={() => signOut().catch(() => {})}>Sign out</button></>;
}
beforeEach(() => {
  channels = []; window.history.replaceState({}, "", "/");
  vi.stubGlobal("BroadcastChannel", class {
    constructor(name) { this.name = name; channels.push(this); }
    postMessage(data) { for (const channel of channels) if (channel !== this && !channel.closed) channel.onmessage?.({ data }); }
    close() { this.closed = true; }
  });
});
afterEach(() => { cleanup(); window.dispatchEvent(new CustomEvent("sourcelens:identity-changed")); vi.unstubAllGlobals(); });
it("keeps the guest account and draft scope after an incorrect sign-in", async () => {
  const guest = { id: "guest", display_name: "Guest", is_guest: true };
  vi.stubGlobal("fetch", vi.fn(async (url) => url.endsWith("/auth/me") ? response({ user: guest }) : response({ detail: { code: "INVALID_CREDENTIALS", message: "Email hoặc mật khẩu chưa đúng." } }, 401)));
  render(<AuthGate>{(props) => <Scene {...props} />}</AuthGate>);
  await screen.findByText("Reader Guest");
  const changed = vi.fn(); window.addEventListener("sourcelens:identity-changed", changed);
  try {
    fireEvent.click(screen.getByRole("button", { name: "Open sign-in" }));
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "qa@example.invalid" } });
    fireEvent.change(screen.getByLabelText("Mật khẩu"), { target: { value: "wrong-password" } });
    fireEvent.click(screen.getByRole("button", { name: "Đăng nhập" }));
    await screen.findByText("Email hoặc mật khẩu chưa đúng.");
    expect(changed).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Về trang chính" }));
    expect(await screen.findByText("Reader Guest")).toBeTruthy();
  } finally { window.removeEventListener("sourcelens:identity-changed", changed); }
});
it("removes the previous reader while checking an identity changed in another tab", async () => {
  let finish;
  const fetch = vi.fn().mockResolvedValueOnce(response({ user: alice })).mockImplementationOnce(() => new Promise((resolve) => { finish = resolve; }));
  vi.stubGlobal("fetch", fetch);
  render(<AuthGate>{(props) => <Scene {...props} />}</AuthGate>);
  await screen.findByText("Reader Alice");
  act(() => sendIdentity("external-bob"));
  expect(screen.queryByText("Reader Alice")).toBeNull();
  expect(screen.getByRole("status").textContent).toContain("Đang tải");
  await waitFor(() => expect(finish).toBeTypeOf("function"));
  await act(async () => finish(response({ user: bob })));
  expect(await screen.findByText("Reader Bob")).toBeTruthy();
  expect(fetch).toHaveBeenCalledTimes(2);
});
it("handles a remote sign-out without rebroadcasting an authentication loop", async () => {
  const fetch = vi.fn().mockResolvedValueOnce(response({ user: alice })).mockResolvedValue(response({}, 401));
  vi.stubGlobal("fetch", fetch);
  render(<AuthGate>{(props) => <Scene {...props} />}</AuthGate>);
  await screen.findByText("Reader Alice");
  act(() => sendIdentity("external-logout"));
  expect(await screen.findByText("Reader Khách")).toBeTruthy();
  await new Promise((resolve) => setTimeout(resolve, 0));
  expect(fetch).toHaveBeenCalledTimes(2);
});
it("does not claim sign-out succeeded when the server could not revoke the session", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(response({ user: alice })).mockRejectedValue(new TypeError("Offline")));
  render(<AuthGate>{(props) => <Scene {...props} />}</AuthGate>);
  fireEvent.click(await screen.findByRole("button", { name: "Sign out" }));
  expect(await screen.findByText("Reader Alice")).toBeTruthy();
  expect((await screen.findByRole("alert")).textContent).toContain("Chưa đăng xuất được");
});
it("ignores its own identity broadcast after a successful local sign-in", async () => {
  const fetch = vi.fn().mockResolvedValueOnce(response({ user: { id: "guest", display_name: "Guest", is_guest: true } })).mockResolvedValue(response({ user: bob }));
  vi.stubGlobal("fetch", fetch);
  render(<AuthGate>{(props) => <Scene {...props} />}</AuthGate>);
  await screen.findByText("Reader Guest");
  fireEvent.click(screen.getByRole("button", { name: "Open sign-in" }));
  fireEvent.change(screen.getByLabelText("Email"), { target: { value: "qa@example.invalid" } });
  fireEvent.change(screen.getByLabelText("Mật khẩu"), { target: { value: "correct-mock-password" } });
  fireEvent.click(screen.getByRole("button", { name: "Đăng nhập" }));
  expect(await screen.findByText("Reader Bob")).toBeTruthy();
  await new Promise((resolve) => setTimeout(resolve, 0));
  expect(fetch).toHaveBeenCalledTimes(2);
});

it("discards the old reader subtree immediately when its session ends", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(response({ user: alice })));
  render(<AuthGate>{({ user }) => <textarea aria-label="Local reader state" defaultValue={user?.display_name ?? "public"} />}</AuthGate>);
  const field = await screen.findByLabelText("Local reader state");
  fireEvent.change(field, { target: { value: "Alice-only draft" } });
  act(() => window.dispatchEvent(new CustomEvent("sourcelens:auth-required")));
  expect(screen.getByLabelText("Local reader state").value).toBe("public");
});
