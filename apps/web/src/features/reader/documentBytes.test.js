/** @vitest-environment jsdom */
import { afterEach, expect, it, vi } from "vitest";
import { clearDocumentBytes, loadDocumentBytes } from "./documentBytes.js";

const report = { sessionId: "chat", id: "document", version_id: "v1" };
afterEach(() => { clearDocumentBytes(); vi.unstubAllGlobals(); });

it("reuses opened bytes and returns a separate transferable copy for each PDF worker", async () => {
  const fetch = vi.fn(async () => ({ ok: true, arrayBuffer: async () => new Uint8Array([1, 2, 3]).buffer }));
  vi.stubGlobal("fetch", fetch);
  const first = await loadDocumentBytes(report);
  new Uint8Array(first)[0] = 99;
  expect([...new Uint8Array(await loadDocumentBytes(report))]).toEqual([1, 2, 3]);
  expect(fetch).toHaveBeenCalledTimes(1);
  await loadDocumentBytes({ ...report, version_id: "v2" });
  expect(fetch).toHaveBeenCalledTimes(2);
});

it("does not publish a response from the previous identity", async () => {
  let respond;
  vi.stubGlobal("fetch", vi.fn(() => new Promise((resolve) => { respond = resolve; })));
  const pending = loadDocumentBytes(report);
  window.dispatchEvent(new CustomEvent("sourcelens:identity-changed"));
  respond({ ok: true, arrayBuffer: async () => new ArrayBuffer(1) });
  await expect(pending).rejects.toMatchObject({ name: "AbortError" });
});

it("expires authorization after the bounded cache lifetime", async () => {
  const fetch = vi.fn(async () => ({ ok: true, arrayBuffer: async () => new ArrayBuffer(1) }));
  vi.stubGlobal("fetch", fetch);
  const now = Date.now();
  const clock = vi.spyOn(Date, "now").mockReturnValue(now);
  await loadDocumentBytes(report);
  clock.mockReturnValue(now + 61_000);
  await loadDocumentBytes(report);
  expect(fetch).toHaveBeenCalledTimes(2);
  clock.mockRestore();
});

it("refreshes the selected file without evicting an unrelated open PDF", async () => {
  const fetch = vi.fn().mockResolvedValueOnce({ ok: true, arrayBuffer: async () => new Uint8Array([1]).buffer })
    .mockResolvedValueOnce({ ok: true, arrayBuffer: async () => new Uint8Array([2]).buffer })
    .mockResolvedValueOnce({ ok: true, arrayBuffer: async () => new Uint8Array([9]).buffer });
  vi.stubGlobal("fetch", fetch);
  await loadDocumentBytes(report); await loadDocumentBytes({ ...report, id: "other" });
  expect([...new Uint8Array(await loadDocumentBytes(report, { force: true }))]).toEqual([9]);
  expect([...new Uint8Array(await loadDocumentBytes({ ...report, id: "other" }))]).toEqual([2]);
  expect([...new Uint8Array(await loadDocumentBytes(report))]).toEqual([9]);
  expect(fetch).toHaveBeenCalledTimes(3);
});
it("does not let an older response replace a successful forced refresh in the cache", async () => {
  let finishOld;
  const fetch = vi.fn().mockImplementationOnce(() => new Promise((resolve) => { finishOld = resolve; }))
    .mockResolvedValueOnce({ ok: true, arrayBuffer: async () => new Uint8Array([9]).buffer });
  vi.stubGlobal("fetch", fetch);
  const first = loadDocumentBytes(report);
  await loadDocumentBytes(report, { force: true });
  finishOld({ ok: true, arrayBuffer: async () => new Uint8Array([1]).buffer }); await first;
  expect([...new Uint8Array(await loadDocumentBytes(report))]).toEqual([9]);
});

it("ignores an old identity's 401 without clearing the new account cache or requesting sign-in", async () => {
  let respond;
  const fetch = vi.fn().mockImplementationOnce(() => new Promise((resolve) => { respond = resolve; }))
    .mockResolvedValueOnce({ ok: true, arrayBuffer: async () => new Uint8Array([9]).buffer });
  vi.stubGlobal("fetch", fetch);
  const authRequired = vi.fn(); window.addEventListener("sourcelens:auth-required", authRequired);
  try {
    const stale = loadDocumentBytes(report);
    window.dispatchEvent(new CustomEvent("sourcelens:identity-changed"));
    await loadDocumentBytes(report);
    respond({ ok: false, status: 401 });
    await expect(stale).rejects.toMatchObject({ name: "AbortError" });
    expect(authRequired).not.toHaveBeenCalled();
    expect([...new Uint8Array(await loadDocumentBytes(report))]).toEqual([9]);
    expect(fetch).toHaveBeenCalledTimes(2);
  } finally { window.removeEventListener("sourcelens:auth-required", authRequired); }
});
it("honors an aborted request even when the PDF is already cached", async () => {
  const fetch = vi.fn(async () => ({ ok: true, arrayBuffer: async () => new ArrayBuffer(1) }));
  vi.stubGlobal("fetch", fetch); await loadDocumentBytes(report);
  const controller = new AbortController(); controller.abort();
  await expect(loadDocumentBytes(report, { signal: controller.signal })).rejects.toMatchObject({ name: "AbortError" });
  expect(fetch).toHaveBeenCalledTimes(1);
});
it("does not duplicate an entire PDF larger than the bounded memory cache", async () => {
  const bytes = new ArrayBuffer(49 * 1024 * 1024);
  const fetch = vi.fn(async () => ({ ok: true, arrayBuffer: async () => bytes }));
  vi.stubGlobal("fetch", fetch);
  expect(await loadDocumentBytes(report)).toBe(bytes);
});
