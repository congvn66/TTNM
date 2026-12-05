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
