import { request } from "./client.js";

const CAPABILITY_KEY = "sourcelens:direct-upload-capability";
let capabilityCache = null;
let capabilityExpiresAt = 0;

function idempotencyKey() {
  if (globalThis.crypto?.randomUUID) return globalThis.crypto.randomUUID();
  return `${Date.now()}-${Math.random().toString(16).slice(2)}-${Math.random().toString(16).slice(2)}`;
}

/** Capability is public and short-lived; signed URLs and upload status are never cached here. */
export async function directUploadCapability({ force = false } = {}) {
  if (!force && capabilityCache && Date.now() < capabilityExpiresAt) return capabilityCache;
  try {
    capabilityCache = await request("/api/v1/uploads/capability");
  } catch (error) {
    // An older backend has no direct-upload endpoint. Falling back is safe
    // before an upload intent exists; errors after intent creation never do.
    if (error?.status === 404) capabilityCache = { enabled: false, status: "unsupported" };
    else throw error;
  }
  capabilityExpiresAt = Date.now() + 30_000;
  try { sessionStorage.setItem(CAPABILITY_KEY, JSON.stringify(capabilityCache)); } catch { /* no session storage */ }
  return capabilityCache;
}

function putFile(url, headers, file, { signal, onProgress }) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    let settled = false;
    const finish = (fn, value) => {
      if (settled) return;
      settled = true;
      signal?.removeEventListener("abort", abort);
      fn(value);
    };
    const abort = () => xhr.abort();
    xhr.open("PUT", url, true);
    xhr.withCredentials = false;
    for (const [name, value] of Object.entries(headers ?? {})) xhr.setRequestHeader(name, value);
    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable) onProgress?.({ phase: "uploading", loaded: event.loaded, total: event.total, percent: Math.round(event.loaded / event.total * 100) });
    };
    xhr.onload = () => xhr.status >= 200 && xhr.status < 300
      ? finish(resolve, { etag: xhr.getResponseHeader("ETag") })
      : finish(reject, new Error(`Kho lưu trữ từ chối tệp (HTTP ${xhr.status}).`));
    xhr.onerror = () => finish(reject, new Error("Không nhận được xác nhận tải tệp. Đang kiểm tra trạng thái để tránh gửi trùng."));
    xhr.onabort = () => finish(reject, new DOMException("Upload aborted", "AbortError"));
    if (signal?.aborted) return abort();
    signal?.addEventListener("abort", abort, { once: true });
    xhr.send(file);
  });
}

function delay(ms, signal) {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(done, ms);
    function done() { signal?.removeEventListener("abort", stop); resolve(); }
    function stop() { clearTimeout(timer); signal?.removeEventListener("abort", stop); reject(new DOMException("Upload aborted", "AbortError")); }
    if (signal?.aborted) stop(); else signal?.addEventListener("abort", stop, { once: true });
  });
}

const UPLOAD_ERRORS = {
  PDF_ENCRYPTED: "Tệp PDF được bảo vệ bằng mật khẩu nên chưa thể thêm.",
  INVALID_PDF: "Tệp không phải PDF hợp lệ.",
  EMPTY_PDF: "Tệp PDF không có trang để đọc.",
  PDF_TOO_LARGE: "Tệp vượt quá giới hạn 100 MiB.",
  PDF_TOO_MANY_PAGES: "Tệp vượt quá giới hạn 500 trang.",
  UPLOAD_HASH_MISMATCH: "Nội dung tệp thay đổi trong khi tải. Hãy chọn lại tệp.",
  UPLOAD_TARGET_CHANGED: "Phiên hoặc thư mục đích đã bị thay đổi. Tệp chưa được thêm.",
};

async function pollUpload(uploadId, { signal, onProgress, timeoutMs = 10 * 60_000 }) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    if (signal?.aborted) throw new DOMException("Upload aborted", "AbortError");
    const state = await request(`/api/v1/uploads/${encodeURIComponent(uploadId)}`, { signal });
    onProgress?.({ phase: state.status, uploadId, percent: 100 });
    if (state.status === "completed") return state;
    if (["rejected", "failed", "cancelled", "expired"].includes(state.status)) {
      const error = new Error(UPLOAD_ERRORS[state.error_code] ?? `Không thể thêm tài liệu (${state.error_code ?? state.status}).`);
      error.code = state.error_code;
      throw error;
    }
    await delay(900, signal);
  }
  const error = new Error("Tệp đã tải lên nhưng đang được kiểm tra lâu hơn dự kiến. Hãy làm mới danh sách tài liệu sau ít phút để xem kết quả.");
  error.code = "UPLOAD_VALIDATION_PENDING";
  error.uploadId = uploadId;
  throw error;
}

/**
 * Direct PUT coordinator. `createPath` is an API control-plane route; document
 * bytes go to the short-lived signed URL with no API cookie or credentials.
 */
export async function directUploadPdf(file, { createPath, target = {}, signal, onProgress } = {}) {
  const byExtension = {
    pdf: "application/pdf",
    md: "text/markdown",
    markdown: "text/markdown",
    docx: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    xlsx: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
  };
  const extension = String(file?.name ?? "").split(".").at(-1)?.toLowerCase();
  const contentType = byExtension[extension] ?? file?.type ?? "application/octet-stream";
  const intent = await request(createPath, {
    method: "POST",
    headers: { "Content-Type": "application/json", "Idempotency-Key": idempotencyKey() },
    body: JSON.stringify({ file_name: file.name, byte_size: file.size, content_type: contentType, ...target }),
    signal,
  });
  const uploadId = intent.upload_id;
  let attemptNo = intent.attempt_no;
  if (intent.status === "completed") return pollUpload(uploadId, { signal, onProgress });
  if (!intent.upload?.url) throw new Error("Máy chủ chưa cấp được đường tải tệp an toàn.");

  onProgress?.({ phase: "uploading", uploadId, loaded: 0, total: file.size, percent: 0 });
  try {
    await putFile(intent.upload.url, intent.upload.headers, file, { signal, onProgress });
  } catch (error) {
    if (error?.name === "AbortError") {
      await request(`/api/v1/uploads/${encodeURIComponent(uploadId)}`, { method: "DELETE" }).catch(() => {});
      throw error;
    }
    // The browser may lose the response after R2 accepted the whole PUT.
    // Complete checks the object itself before deciding whether a retry is needed.
  }

  let completion;
  try {
    completion = await request(`/api/v1/uploads/${encodeURIComponent(uploadId)}/complete`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ attempt_no: attemptNo }), signal,
    });
  } catch (error) {
    if (error?.code === "UPLOAD_FINALIZE_IN_PROGRESS") {
      completion = { status: "finalizing" };
    } else if (error?.status === 503) {
      // The initial PUT may have failed or its response may have been lost.
      // The server checks the object first, then a renewed attempt can retry
      // without creating a second document.
      const renewed = await request(`/api/v1/uploads/${encodeURIComponent(uploadId)}/renew`, { method: "POST", signal });
      attemptNo = renewed.attempt_no;
      await putFile(renewed.upload.url, renewed.upload.headers, file, { signal, onProgress });
      completion = await request(`/api/v1/uploads/${encodeURIComponent(uploadId)}/complete`, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ attempt_no: attemptNo }), signal,
      });
    } else {
      throw error;
    }
  }
  onProgress?.({ phase: completion.status ?? "validating", uploadId, percent: 100 });
  const state = await pollUpload(uploadId, { signal, onProgress });
  if (!state.document) throw new Error("Tài liệu đã được xác minh. Hãy làm mới danh sách để mở tệp.");
  return { ...state, document: state.document };
}

export async function uploadPdf({ file, createPath, legacyPath, target, signal, onProgress }) {
  const capability = await directUploadCapability();
  if (capability?.enabled) {
    return directUploadPdf(file, { createPath, target, signal, onProgress });
  }
  const form = new FormData();
  form.append("file", file);
  return request(legacyPath, { method: "POST", body: form, signal, timeoutMs: 180_000 });
}

export function clearDirectUploadCapability() {
  capabilityCache = null;
  capabilityExpiresAt = 0;
  try { sessionStorage.removeItem(CAPABILITY_KEY); } catch { /* no session storage */ }
}
