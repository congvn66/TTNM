/** @vitest-environment jsdom */
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
const { requestMock } = vi.hoisted(() => ({ requestMock: vi.fn() }));
vi.mock("../../shared/api/client.js", () => ({ API: "http://localhost:8000", request: requestMock }));
import { SourceViewer } from "./SourceViewer.jsx";
import { clearQueryCache } from "../../shared/api/queryCache.js";
const report = { id: "doc", sessionId: "chat", version_id: "v1", source_format: "markdown", file_name: "Mock.md", extraction_status: "ready" };
const props = { report, onFocus: vi.fn(), onClearFocus: vi.fn() };
const region = (n) => ({ id: `p${n}`, kind: "paragraph", text: `Mock paragraph ${n}`, source_offset: n, origins: [{ type: "md_span", line_start: n + 1, line_end: n + 1 }] });
const page = (offset) => ({ next_offset: offset + 40, source_regions: Array.from({ length: 40 }, (_, i) => region(offset + i)) });
const focus = (n, nonce = n) => ({ source_region_id: `p${n}`, nonce });
const detailCalls = () => requestMock.mock.calls.filter(([path]) => path.includes("/source-regions/"));
beforeEach(() => { window.dispatchEvent(new CustomEvent("sourcelens:identity-changed")); Element.prototype.scrollIntoView = vi.fn(); });
afterEach(() => { cleanup(); clearQueryCache(); requestMock.mockReset(); vi.restoreAllMocks(); });
function api(detail = async () => region(80)) {
  requestMock.mockImplementation(async (path, options) => path.includes("/source-regions/") ? detail(path, options)
    : page(Number(new URL(path, "http://local").searchParams.get("offset"))));
}
it("uses one region lookup and one bounded page to open an off-page citation", async () => {
  api(); const mounted = render(<SourceViewer {...props} />);
  await screen.findByText("Mock paragraph 0");
  mounted.rerender(<SourceViewer {...props} focus={focus(80)} />);
  await waitFor(() => expect(document.querySelector('[data-source-region="p80"]')).not.toBeNull());
  expect(detailCalls()).toHaveLength(1);
  expect(requestMock.mock.calls.filter(([path]) => path.includes("/source?")).map(([path]) => new URL(path, "http://local").searchParams.get("offset"))).toEqual(["0", "67"]);
});
it("shows source navigation progress without hiding the document", async () => {
  let finish; api(() => new Promise((resolve) => { finish = resolve; }));
  const mounted = render(<SourceViewer {...props} />); await screen.findByText("Mock paragraph 0");
  mounted.rerender(<SourceViewer {...props} focus={focus(80)} />);
  expect((await screen.findByRole("status")).textContent).toContain("Đang mở vị trí");
  expect(screen.getByText("Mock paragraph 0")).toBeTruthy();
  await act(async () => finish(region(80)));
  await waitFor(() => expect(document.querySelector('[data-source-region="p80"]')).not.toBeNull());
});
it("offers retry when a citation lookup fails, without treating it as an empty document", async () => {
  let fail = true; api(async () => { if (fail) throw new Error("Offline"); return region(80); });
  const mounted = render(<SourceViewer {...props} />); await screen.findByText("Mock paragraph 0");
  mounted.rerender(<SourceViewer {...props} focus={focus(80)} />);
  expect((await screen.findByRole("alert")).textContent).toContain("Chưa mở được vị trí");
  expect(screen.getByText("Mock paragraph 0")).toBeTruthy();
  fail = false; fireEvent.click(screen.getByRole("button", { name: "Thử mở vị trí" }));
  expect(document.activeElement).toBe(screen.getByRole("region", { name: "Nội dung tài liệu" }));
  await waitFor(() => expect(document.querySelector('[data-source-region="p80"]')).not.toBeNull());
  expect(detailCalls()).toHaveLength(2);
});

it("opens an already loaded citation without a detail lookup", async () => {
  api(); const mounted = render(<SourceViewer {...props} />); await screen.findByText("Mock paragraph 0");
  mounted.rerender(<SourceViewer {...props} focus={focus(3)} />);
  await waitFor(() => expect(Element.prototype.scrollIntoView).toHaveBeenCalled());
  expect(detailCalls()).toHaveLength(0);
  expect(document.querySelector('[data-source-region="p3"]').classList.contains("focused")).toBe(true);
});
it("shows and scrolls to a verified historical excerpt when no current ordinal exists", async () => {
  api(async () => ({ ...region(80), source_offset: null, text: "Verified old excerpt" }));
  const mounted = render(<SourceViewer {...props} />); await screen.findByText("Mock paragraph 0");
  mounted.rerender(<SourceViewer {...props} focus={{ ...focus(80), quote: "Unverified client quote" }} />);
  const excerpt = await screen.findByRole("region", { name: "Đoạn trích đã xác minh" });
  expect(excerpt.textContent).toContain("Verified old excerpt");
  expect(screen.queryByText("Unverified client quote")).toBeNull();
  await waitFor(() => expect(Element.prototype.scrollIntoView.mock.instances).toContain(excerpt));
  expect(requestMock.mock.calls.filter(([path]) => path.includes("/source?"))).toHaveLength(1);
});
it("keeps a verified excerpt if its source window is temporarily unavailable, and retries the window", async () => {
  let failWindow = true; api();
  requestMock.mockImplementation(async (path) => {
    if (path.includes("/source-regions/")) return region(80);
    const offset = Number(new URL(path, "http://local").searchParams.get("offset"));
    if (offset === 67 && failWindow) throw new Error("Offline");
    return page(offset);
  });
  const mounted = render(<SourceViewer {...props} />); await screen.findByText("Mock paragraph 0");
  mounted.rerender(<SourceViewer {...props} focus={focus(80)} />);
  expect((await screen.findByRole("region", { name: "Đoạn trích đã xác minh" })).textContent).toContain("Mock paragraph 80");
  failWindow = false; fireEvent.click(screen.getByRole("button", { name: "Thử mở vị trí" }));
  await waitFor(() => expect(document.querySelector('[data-source-region="p80"]')).not.toBeNull());
  expect(screen.queryByRole("region", { name: "Đoạn trích đã xác minh" })).toBeNull();
});
it("checks the exact ordinal if a bounded context window omits the target", async () => {
  requestMock.mockImplementation(async (path) => {
    if (path.includes("/source-regions/")) return region(80);
    const params = new URL(path, "http://local").searchParams;
    const offset = Number(params.get("offset"));
    return offset === 67 ? { next_offset: 68, source_regions: [region(67)] }
      : offset === 80 ? { next_offset: null, source_regions: [region(80)] } : page(offset);
  });
  const mounted = render(<SourceViewer {...props} />); await screen.findByText("Mock paragraph 0");
  mounted.rerender(<SourceViewer {...props} focus={focus(80)} />);
  await waitFor(() => expect(document.querySelector('[data-source-region="p80"]')).not.toBeNull());
  expect(requestMock.mock.calls.some(([path]) => path.endsWith("offset=80&limit=1"))).toBe(true);
});
it("does not label a missing target as reached merely because an ordinal was returned", async () => {
  requestMock.mockImplementation(async (path) => path.includes("/source-regions/") ? region(80)
    : path.includes("offset=0&") ? page(0) : { source_regions: [region(67)] });
  const mounted = render(<SourceViewer {...props} />); await screen.findByText("Mock paragraph 0");
  mounted.rerender(<SourceViewer {...props} focus={focus(80)} />);
  expect((await screen.findByRole("region", { name: "Đoạn trích đã xác minh" })).textContent).toContain("Mock paragraph 80");
  expect(document.querySelector('[data-source-region="p80"]')).toBeNull();
  expect(screen.getByText(/chưa mở được vị trí trong tài liệu/)).toBeTruthy();
});
it("rejects a mismatched region rather than displaying its text or the client's quote", async () => {
  api(async () => ({ ...region(99), text: "Wrong source" }));
  const mounted = render(<SourceViewer {...props} />); await screen.findByText("Mock paragraph 0");
  mounted.rerender(<SourceViewer {...props} focus={{ ...focus(80), quote: "Client quote" }} />);
  await screen.findByRole("alert");
  expect(screen.queryByText("Wrong source")).toBeNull(); expect(screen.queryByText("Client quote")).toBeNull();
  expect(screen.getByText("Mock paragraph 0")).toBeTruthy();
});
it("treats a missing citation as a local error, but hides the source after access is denied", async () => {
  let status = 404;
  api(async () => { throw Object.assign(new Error("Not found"), { status, code: "SOURCE_REGION_NOT_FOUND" }); });
  const mounted = render(<SourceViewer {...props} />); await screen.findByText("Mock paragraph 0");
  mounted.rerender(<SourceViewer {...props} focus={focus(80)} />);
  await screen.findByRole("alert"); expect(screen.getByText("Mock paragraph 0")).toBeTruthy();
  status = 403; fireEvent.click(screen.getByRole("button", { name: "Thử mở vị trí" }));
  await waitFor(() => expect(screen.queryByText("Mock paragraph 0")).toBeNull());
  expect(screen.getByRole("alert").textContent).toContain("không còn truy cập");
});
it("ignores a slower previous citation after the next one is selected", async () => {
  let finishOld;
  api((path) => path.endsWith("p80") ? new Promise((resolve) => { finishOld = resolve; }) : Promise.resolve(region(90)));
  const mounted = render(<SourceViewer {...props} />); await screen.findByText("Mock paragraph 0");
  mounted.rerender(<SourceViewer {...props} focus={focus(80)} />);
  await waitFor(() => expect(finishOld).toBeTypeOf("function"));
  mounted.rerender(<SourceViewer {...props} focus={focus(90)} />);
  await waitFor(() => expect(document.querySelector('[data-source-region="p90"]')).not.toBeNull());
  await act(async () => finishOld({ ...region(80), source_offset: null, text: "Old late excerpt" }));
  expect(screen.queryByText("Old late excerpt")).toBeNull();
  expect(document.querySelector('[data-source-region="p90"]').classList.contains("focused")).toBe(true);
  expect(detailCalls()[0][1].signal.aborted).toBe(true);
});
it("does not merge a citation response into a different document version", async () => {
  let finishOld; api(() => new Promise((resolve) => { finishOld = resolve; }));
  const mounted = render(<SourceViewer {...props} />); await screen.findByText("Mock paragraph 0");
  mounted.rerender(<SourceViewer {...props} focus={focus(80)} />);
  await waitFor(() => expect(finishOld).toBeTypeOf("function"));
  mounted.rerender(<SourceViewer {...props} report={{ ...report, version_id: "v2" }} />);
  await screen.findByText("Mock paragraph 0");
  await act(async () => finishOld(region(80)));
  expect(document.querySelector('[data-source-region="p80"]')).toBeNull();
  expect(screen.queryByRole("region", { name: "Đoạn trích đã xác minh" })).toBeNull();
});
