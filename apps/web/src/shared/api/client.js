// AI work runs as jobs. Ordinary HTTP calls need a bounded full-response deadline.
export const REQUEST_TIMEOUT_MS = 30_000;
let identityEpoch = 0;
const activeRequests = new Set();
const seenIdentities = new Set();
function identityChanged(event = {}) {
  const nonce = event.detail?.nonce;
  if (nonce && seenIdentities.has(nonce)) return;
  if (nonce) {
    seenIdentities.add(nonce);
    while (seenIdentities.size > 32) seenIdentities.delete(seenIdentities.values().next().value);
  }
  identityEpoch += 1;
  for (const controller of activeRequests) controller.abort();
  activeRequests.clear();
}
if (typeof window !== "undefined") window.addEventListener("sourcelens:identity-changed", identityChanged);
if (import.meta.hot) import.meta.hot.dispose(() => {
  window.removeEventListener("sourcelens:identity-changed", identityChanged);
  identityChanged();
});

function emitRequestMetric(metric) {
  if (typeof window === "undefined") return;
  window.dispatchEvent(new CustomEvent("sourcelens:request", { detail: metric }));
}

// In Vite development the UI and API run on separate ports. Keep a safe
// local default so a missing .env value cannot silently send API requests to
// the Vite dev server (which produces the misleading "backend unavailable"
// screen). Production deployments can still provide VITE_API_URL or use the
// same-origin fallback.
const LOOPBACK_HOSTS = new Set(["127.0.0.1", "localhost", "[::1]"]);

// The browser treats localhost and 127.0.0.1 as different sites, so the
// session cookie set by an API on one is not sent from a page on the other.
// When both are this computer, call the API by the name the page uses.
export function sameLoopbackName(base, pageHost = window.location.hostname) {
  try {
    const url = new URL(base);
    if (LOOPBACK_HOSTS.has(url.hostname) && LOOPBACK_HOSTS.has(pageHost) && url.hostname !== pageHost) url.hostname = pageHost;
    return url.toString();
  } catch {
    return base;
  }
}

// Keep API absolute even when Vite proxies same-origin requests. PDF/Word
// readers also use it as the base argument of new URL(), where "" is invalid.
export function resolveApiBase(base, page = window.location) {
  const absolute = new URL(base || page.origin, page.origin).href;
  return sameLoopbackName(absolute, page.hostname).replace(/\/$/, "");
}

export const API = resolveApiBase(
  window.SOURCELENS_API
  ?? import.meta.env.VITE_API_URL
  ?? (import.meta.env.DEV ? "http://127.0.0.1:8000" : window.location.origin),
);

// Text for errors the client creates itself. A server error shows the
// server's own detail.message, the single source of user text for it.
export const CLIENT_ERRORS = {
  network: "Không kết nối được. Thử lại.",
  timeout: "Không nhận được phản hồi. Thử lại.",
  unknown: "Đã xảy ra lỗi. Thử lại.",
  invalidResponse: "Phản hồi chưa hợp lệ. Thử lại.",
};

function extractError(body, status) {
  const detail = body?.detail && typeof body.detail === "object" && !Array.isArray(body.detail) ? body.detail : {};
  const message = typeof detail.message === "string" && detail.message.trim() ? detail.message.trim() : CLIENT_ERRORS.unknown;
  const error = new Error(message);
  error.status = status;
  error.code = detail.code;
  error.traceId = detail.trace_id ?? detail.traceId;
  // Extra fields some errors carry, e.g. the possible readings of an ambiguous number.
  error.detail = detail;
  return error;
}

function clientError(message, code) {
  return Object.assign(new Error(message), { code });
}

export async function request(path, options = {}) {
  const { signal: callerSignal, timeoutMs = REQUEST_TIMEOUT_MS, notifyUnauthorized = true, ...fetchOptions } = options;
  callerSignal?.throwIfAborted();
  if (!Number.isFinite(timeoutMs) || timeoutMs <= 0) throw new RangeError("timeoutMs must be positive");
  const requestId = crypto.randomUUID();
  const startedAt = performance.now();
  const startedIn = identityEpoch;
  const method = fetchOptions.method ?? "GET";
  const controller = new AbortController();
  const cancel = () => controller.abort();
  callerSignal?.addEventListener("abort", cancel, { once: true });
  activeRequests.add(controller);
  let timedOut = false;
  let response;
  let serverError;
  let succeeded = false;
  let metricError;
  let stopListener;
  const stopped = new Promise((_, reject) => {
    stopListener = () => reject(new DOMException("Request cancelled", "AbortError"));
    controller.signal.addEventListener("abort", stopListener, { once: true });
  });
  const timeout = window.setTimeout(() => { timedOut = true; controller.abort(); }, timeoutMs);
  const checkContext = () => {
    if (identityEpoch !== startedIn) throw new DOMException("Identity changed", "AbortError");
    controller.signal.throwIfAborted();
  };
  const read = async () => {
    response = await fetch(`${API}${path}`, {
      ...fetchOptions, signal: controller.signal, credentials: "include",
      headers: { "X-Trace-Id": requestId, ...(fetchOptions.headers ?? {}) },
    });
    checkContext();
    let body = {};
    if (response.status !== 204) {
      try { body = await response.json(); }
      catch {
        checkContext();
        if (response.ok) throw clientError(CLIENT_ERRORS.invalidResponse, "INVALID_RESPONSE");
      }
    }
    checkContext();
    return body;
  };
  try {
    const body = await Promise.race([read(), stopped]);
    if (!response.ok) {
      serverError = extractError(body, response.status);
      if (response.status === 401 && notifyUnauthorized && typeof window !== "undefined") {
        // The current 401 is already authoritative; do not cancel its own local error handler.
        activeRequests.delete(controller);
        window.dispatchEvent(new CustomEvent("sourcelens:auth-required"));
      }
      throw serverError;
    }
    succeeded = true;
    return body;
  } catch (error) {
    if (serverError && error === serverError) { metricError = error.code ?? "HTTP_ERROR"; throw error; }
    if (identityEpoch !== startedIn || callerSignal?.aborted) {
      metricError = "CANCELLED"; throw new DOMException("Request cancelled", "AbortError");
    }
    if (timedOut) { metricError = "TIMEOUT"; throw clientError(CLIENT_ERRORS.timeout, "REQUEST_TIMEOUT"); }
    if (controller.signal.aborted) { metricError = "CANCELLED"; throw new DOMException("Request cancelled", "AbortError"); }
    if (error?.code === "INVALID_RESPONSE") { metricError = error.code; throw error; }
    metricError = "NETWORK_ERROR";
    throw clientError(CLIENT_ERRORS.network, "NETWORK_ERROR");
  } finally {
    window.clearTimeout(timeout);
    callerSignal?.removeEventListener("abort", cancel);
    controller.signal.removeEventListener("abort", stopListener);
    activeRequests.delete(controller);
    emitRequestMetric({ request_id: requestId, method, path, status: response?.status ?? 0, ok: succeeded,
      duration_ms: Math.round(performance.now() - startedAt), error: metricError,
      response_bytes: Number(response?.headers?.get("content-length") ?? 0) || undefined,
      server_timing: response?.headers?.get("server-timing") || undefined, at: new Date().toISOString() });
  }
}
