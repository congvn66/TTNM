/** @vitest-environment jsdom */
import { afterEach, describe, expect, it, vi } from "vitest";
import { CLIENT_ERRORS, request, sameLoopbackName, resolveApiBase } from "./client.js";

afterEach(() => { vi.unstubAllGlobals(); vi.useRealTimers(); });

function respond(status, body) {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: false, status, headers: new Headers(), json: async () => body }));
}

it.each([
  ["AI_ANSWER_TIMEOUT", 504],
  ["NUMBER_FORMAT_AMBIGUOUS", 422],
  ["SOME_CODE_THE_WEB_NEVER_SAW", 500],
])("shows the server's own message for %s", async (code, status) => {
  respond(status, { detail: { code, message: "Thông báo do máy chủ viết.", readings: ["1250"] } });
  await expect(request("/x")).rejects.toMatchObject({ code, status, message: "Thông báo do máy chủ viết.", detail: { readings: ["1250"] } });
});

it.each([
  ["no message", { detail: { code: "X" } }],
  ["a plain string detail", { detail: "Not Found" }],
  ["a request-shape list", { detail: [{ loc: ["body"], msg: "field required" }] }],
  ["no body", {}],
])("uses the client's own text when the server sends %s", async (_, body) => {
  respond(422, body);
  await expect(request("/x")).rejects.toMatchObject({ status: 422, message: CLIENT_ERRORS.unknown });
});

it("uses the client's own text when the network fails", async () => {
  vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));
  await expect(request("/x")).rejects.toMatchObject({ message: CLIENT_ERRORS.network });
});

describe("sameLoopbackName", () => {
  it("calls a loopback API by the name the page uses", () => {
    expect(sameLoopbackName("http://127.0.0.1:8010", "localhost")).toBe("http://localhost:8010/");
    expect(sameLoopbackName("http://localhost:8010", "127.0.0.1")).toBe("http://127.0.0.1:8010/");
  });

  it("leaves other hosts alone", () => {
    expect(sameLoopbackName("https://api.example.com", "localhost")).toBe("https://api.example.com/");
    expect(sameLoopbackName("http://127.0.0.1:8010", "app.example.com")).toBe("http://127.0.0.1:8010/");
  });
});

it("ignores an old account's 401 instead of requesting sign-in for a new account", async () => {
  let finish;
  vi.stubGlobal("fetch", vi.fn(() => new Promise((resolve) => { finish = resolve; })));
  const auth = vi.fn(); window.addEventListener("sourcelens:auth-required", auth);
  try {
    const pending = request("/account").catch((error) => error);
    window.dispatchEvent(new CustomEvent("sourcelens:identity-changed"));
    finish({ ok: false, status: 401, headers: new Headers(), json: async () => ({}) });
    expect(await pending).toMatchObject({ name: "AbortError" });
    expect(auth).not.toHaveBeenCalled();
  } finally { window.removeEventListener("sourcelens:auth-required", auth); }
});
it("rejects private response data that finishes after identity changed", async () => {
  let finishBody;
  vi.stubGlobal("fetch", vi.fn(async () => ({ ok: true, status: 200, headers: new Headers(), json: () => new Promise((resolve) => { finishBody = resolve; }) })));
  const pending = request("/private").catch((error) => error);
  await Promise.resolve(); await Promise.resolve();
  window.dispatchEvent(new CustomEvent("sourcelens:identity-changed"));
  finishBody({ secret: "old-account" });
  expect(await pending).toMatchObject({ name: "AbortError" });
});
it("treats deliberate cancellation as cancellation rather than a network timeout", async () => {
  const controller = new AbortController();
  vi.stubGlobal("fetch", vi.fn((_, { signal }) => new Promise((_, reject) => signal.addEventListener("abort", () => reject(new DOMException("Aborted", "AbortError")), { once: true }))));
  const metric = vi.fn(); window.addEventListener("sourcelens:request", metric);
  try {
    const pending = request("/cancel", { signal: controller.signal }).catch((error) => error);
    controller.abort(); expect(await pending).toMatchObject({ name: "AbortError" });
    expect(metric.mock.calls.at(-1)[0].detail.error).toBe("CANCELLED");
  } finally { window.removeEventListener("sourcelens:request", metric); }
});
it("applies its deadline to the response body and does not pass timeoutMs into fetch", async () => {
  vi.useFakeTimers();
  const fetch = vi.fn(async () => ({ ok: true, status: 200, headers: new Headers(), json: () => new Promise(() => {}) }));
  vi.stubGlobal("fetch", fetch);
  const finished = vi.fn();
  const pending = request("/slow-body", { timeoutMs: 50 }).then(() => finished("unexpected success"), (error) => finished(error));
  await vi.advanceTimersByTimeAsync(51);
  expect(finished).toHaveBeenCalledTimes(1);
  expect(finished.mock.calls[0][0]).toMatchObject({ code: "REQUEST_TIMEOUT", message: CLIENT_ERRORS.timeout });
  expect(fetch.mock.calls[0][1].timeoutMs).toBeUndefined();
  await pending;
});
it("does not start a request whose caller has already canceled it", async () => {
  const fetch = vi.fn(); vi.stubGlobal("fetch", fetch);
  const controller = new AbortController(); controller.abort();
  await expect(request("/unused", { signal: controller.signal })).rejects.toMatchObject({ name: "AbortError" });
  expect(fetch).not.toHaveBeenCalled();
});
it("reports invalid successful JSON rather than converting it to empty data", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => ({ ok: true, status: 200, headers: new Headers(), json: async () => { throw new SyntaxError("Bad JSON"); } })));
  await expect(request("/invalid-json")).rejects.toMatchObject({ code: "INVALID_RESPONSE" });
});

it("preserves the current 401's local error even when its notification changes identity", async () => {
  respond(401, { detail: { code: "SESSION_EXPIRED", message: "Phiên đăng nhập đã hết hạn." } });
  const notify = vi.fn(() => window.dispatchEvent(new CustomEvent("sourcelens:identity-changed", { detail: { nonce: crypto.randomUUID() } })));
  window.addEventListener("sourcelens:auth-required", notify);
  try {
    await expect(request("/private")).rejects.toMatchObject({ status: 401, code: "SESSION_EXPIRED" });
    expect(notify).toHaveBeenCalledTimes(1);
  } finally { window.removeEventListener("sourcelens:auth-required", notify); }
});
it("accepts an empty successful DELETE response without attempting to parse JSON", async () => {
  const json = vi.fn();
  vi.stubGlobal("fetch", vi.fn(async () => ({ ok: true, status: 204, headers: new Headers(), json })));
  await expect(request("/resource", { method: "DELETE" })).resolves.toEqual({});
  expect(json).not.toHaveBeenCalled();
});

describe("same-origin local API", () => {
  const page = { origin: "http://127.0.0.1:4173", hostname: "127.0.0.1" };
  it("resolves an empty API URL to an absolute reader base", () => {
    const base = resolveApiBase("", page);
    expect(base).toBe(page.origin);
    expect(new URL("/api/v1/sessions/c/documents/d/file", base).href)
      .toBe("http://127.0.0.1:4173/api/v1/sessions/c/documents/d/file");
  });
  it("retains explicit API ports and aligns localhost cookies", () => {
    expect(resolveApiBase("http://localhost:8100", page)).toBe("http://127.0.0.1:8100");
    expect(resolveApiBase("https://api.example.com", page)).toBe("https://api.example.com");
  });
});
