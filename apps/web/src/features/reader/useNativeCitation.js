import { useEffect, useRef, useState } from "react";
import { request } from "../../shared/api/client.js";

const denied = (error) => [401, 403, 410].includes(error?.status)
  || (error?.status === 404 && ["DOCUMENT_NOT_FOUND", "SESSION_NOT_FOUND"].includes(error?.code));

/** Resolve a citation once per intent, then fetch only its bounded source window. */
export function useNativeCitation({ base, scope, source, focus, readPage, onPages, onAccessLost, pageSize = 40 }) {
  const regionId = focus?.source_region_id;
  const intent = JSON.stringify([scope, regionId ?? "", focus?.nonce ?? ""]);
  const enabled = Boolean(source && regionId);
  const [attempt, setAttempt] = useState(0);
  const [state, setState] = useState(null);
  const latest = useRef(null);
  latest.current = { intent, enabled, source };

  useEffect(() => {
    if (!enabled) return undefined;
    const controller = new AbortController();
    const current = () => !controller.signal.aborted && latest.current.intent === intent && latest.current.enabled;
    const update = (value) => { if (current()) setState({ intent, ...value }); };
    const visible = latest.current.source.source_regions?.find((item) => item.id === regionId);
    if (visible) { update({ status: "ready", region: visible }); return () => controller.abort(); }
    update({ status: "loading" });
    let verified = null;
    const resolve = async () => {
      try {
        const region = await request(`${base}/source-regions/${encodeURIComponent(regionId)}`, { signal: controller.signal });
        if (!current()) return;
        if (region?.id !== regionId) throw new Error("Citation region mismatch");
        verified = region;
        if (!Number.isSafeInteger(region.source_offset) || region.source_offset < 0) {
          update({ status: "excerpt", region });
          return;
        }
        const offset = Math.max(0, region.source_offset - Math.floor(pageSize / 3));
        const page = await readPage(offset, pageSize, controller.signal, attempt > 0);
        if (!current()) return;
        const pages = [page];
        if (!page.source_regions?.some((item) => item.id === regionId)) {
          pages.push(await readPage(region.source_offset, 1, controller.signal, attempt > 0));
          if (!current()) return;
        }
        if (!pages.some((item) => item.source_regions?.some((entry) => entry.id === regionId))) {
          update({ status: "excerpt", region });
          return;
        }
        onPages(pages);
        update({ status: "ready", region });
      } catch (error) {
        if (!current() || error?.name === "AbortError") return;
        if (denied(error)) { onAccessLost(error); update({ status: "error" }); }
        else update({ status: verified ? "excerpt" : "error", region: verified });
      }
    };
    resolve();
    return () => controller.abort();
  }, [intent, enabled, attempt, base, regionId, readPage, onPages, onAccessLost, pageSize]);

  const visible = source?.source_regions?.find((item) => item.id === regionId);
  const result = !enabled ? { status: "idle" } : state?.intent === intent ? state
    : visible ? { status: "ready", region: visible } : { status: "loading" };
  return { ...result, retry: () => setAttempt((value) => value + 1) };
}
