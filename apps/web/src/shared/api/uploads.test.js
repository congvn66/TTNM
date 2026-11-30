import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const { requestMock } = vi.hoisted(() => ({ requestMock: vi.fn() }));
vi.mock("./client.js", () => ({ request: requestMock }));

import { clearDirectUploadCapability, uploadPdf } from "./uploads.js";

class FakeXHR {
  static latest;
  static sentFiles = [];
  constructor() { FakeXHR.latest = this; this.headers = {}; this.upload = {}; this.status = 200; this.withCredentials = true; }
  open(method, url) { this.method = method; this.url = url; }
  setRequestHeader(name, value) { this.headers[name] = value; }
  getResponseHeader() { return '"r2-etag"'; }
  send(file) { this.file = file; FakeXHR.sentFiles.push(file); queueMicrotask(() => this.onload()); }
  abort() { this.onabort?.(); }
}

beforeEach(() => { clearDirectUploadCapability(); FakeXHR.sentFiles = []; vi.stubGlobal("XMLHttpRequest", FakeXHR); requestMock.mockReset(); });
afterEach(() => { vi.unstubAllGlobals(); clearDirectUploadCapability(); });

describe("direct PDF upload coordinator", () => {
  it("sends PDF bytes to the signed URL without API credentials, then polls until published", async () => {
    const file = new File(["%PDF-1.4 test"], "report.pdf", { type: "application/pdf" });
    requestMock
      .mockResolvedValueOnce({ enabled: true })
      .mockResolvedValueOnce({ upload_id: "up-1", document_id: "doc-1", status: "created", attempt_no: 1, upload: { method: "PUT", url: "https://r2.test/signed-secret", headers: { "Content-Type": "application/pdf" } } })
      .mockResolvedValueOnce({ upload_id: "up-1", status: "validating" })
      .mockResolvedValueOnce({ upload_id: "up-1", status: "validating" })
      .mockResolvedValueOnce({ upload_id: "up-1", status: "completed", session_id: "session-1", document: { id: "doc-1", file_name: "report.pdf" } });

    const result = await uploadPdf({ file, createPath: "/api/v1/sessions/session-1/uploads", legacyPath: "/api/v1/sessions/session-1/documents" });
    expect(FakeXHR.latest.method).toBe("PUT");
    expect(FakeXHR.latest.withCredentials).toBe(false);
    expect(FakeXHR.latest.headers).toEqual({ "Content-Type": "application/pdf" });
    expect(FakeXHR.sentFiles).toEqual([file]);
    expect(requestMock.mock.calls.some(([path]) => String(path).includes("signed-secret"))).toBe(false);
    expect(result.document.id).toBe("doc-1");
    expect(result.session_id).toBe("session-1");
  });

  it("uses the legacy FormData route only when direct upload is explicitly disabled", async () => {
    requestMock.mockResolvedValueOnce({ enabled: false }).mockResolvedValueOnce({ document: { id: "legacy" } });
    const result = await uploadPdf({
      file: new File(["%PDF-1.4"], "legacy.pdf", { type: "application/pdf" }),
      createPath: "/api/v1/sessions/s/uploads",
      legacyPath: "/api/v1/sessions/s/documents",
    });
    expect(result.document.id).toBe("legacy");
    const [, options] = requestMock.mock.calls[1];
    expect(options.method).toBe("POST");
    expect(options.body.get("file").name).toBe("legacy.pdf");
  });
});
