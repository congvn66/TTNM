import { afterEach, describe, expect, it, vi } from "vitest";
import { clearQueryCache, invalidateQueries, queryCache, queryCacheSize } from "./queryCache.js";

afterEach(() => clearQueryCache());

describe("account scoped query cache", () => {
  it("deduplicates in flight requests and returns fresh data", async () => {
    let resolve;
    const fetcher = vi.fn(() => new Promise((done) => { resolve = done; }));
    const first = queryCache(["account-a", "projects"], fetcher, { staleTime: 1000 });
    const second = queryCache(["account-a", "projects"], fetcher, { staleTime: 1000 });
    await Promise.resolve();
    resolve(["p1"]);
    await expect(first).resolves.toEqual(["p1"]);
    await expect(second).resolves.toEqual(["p1"]);
    await expect(queryCache(["account-a", "projects"], fetcher, { staleTime: 1000 })).resolves.toEqual(["p1"]);
    expect(fetcher).toHaveBeenCalledTimes(1);
  });

  it("keeps account scopes isolated and invalidates by prefix", async () => {
    await queryCache(["a", "library", "p1"], async () => [1], { staleTime: 1000 });
    await queryCache(["b", "library", "p1"], async () => [2], { staleTime: 1000 });
    invalidateQueries(["a", "library"]);
    expect(queryCacheSize()).toBe(2);
    await expect(queryCache(["b", "library", "p1"], async () => [3], { staleTime: 1000 })).resolves.toEqual([2]);
    await expect(queryCache(["a", "library", "p1"], async () => [3], { staleTime: 1000 })).resolves.toEqual([3]);
  });

  it("does not cache a failed request", async () => {
    const fetcher = vi.fn().mockRejectedValueOnce(new Error("offline")).mockResolvedValue([1]);
    await expect(queryCache(["a", "projects"], fetcher)).rejects.toThrow("offline");
    await expect(queryCache(["a", "projects"], fetcher)).resolves.toEqual([1]);
  });
});

it("does not restart an old account loader after the cache is cleared", async () => {
  const done = [];
  const fetcher = vi.fn(() => new Promise((resolve) => done.push(resolve)));
  const pending = queryCache(["old-account", "private"], fetcher).catch((error) => error);
  await Promise.resolve(); clearQueryCache();
  await new Promise((resolve) => setTimeout(resolve, 0));
  expect(fetcher).toHaveBeenCalledTimes(1);
  expect(await pending).toMatchObject({ name: "AbortError" });
  for (const resolve of done) resolve("old-data");
  expect(queryCacheSize()).toBe(0);
});
it("replaces a forced read with the new loader, without replaying the cancelled loader", async () => {
  let oldFinish;
  const oldLoader = vi.fn(() => new Promise((resolve) => { oldFinish = resolve; }));
  const freshLoader = vi.fn(async () => "fresh");
  const old = queryCache(["same", "scope"], oldLoader).catch((error) => error);
  await Promise.resolve();
  expect(await queryCache(["same", "scope"], freshLoader, { force: true })).toBe("fresh");
  expect(await old).toMatchObject({ name: "AbortError" });
  oldFinish("obsolete");
  expect(oldLoader).toHaveBeenCalledTimes(1); expect(freshLoader).toHaveBeenCalledTimes(1);
});
