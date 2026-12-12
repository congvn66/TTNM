import { useEffect, useLayoutEffect, useRef, useState } from "react";

function readOrder(key) {
  try {
    const value = JSON.parse(localStorage.getItem(key));
    return Array.isArray(value)
      ? [...new Set(value.filter((id) => typeof id === "string"))].slice(
          0,
          5000,
        )
      : [];
  } catch {
    return [];
  }
}

/** Presentation order only. Never moves an object, chat or database relationship. */
export function useDocumentLayout(reports, scope, projectId, listRef) {
  const key = `sourcelens-document-order:${scope}:${projectId}`;
  const [saved, setSaved] = useState(() => ({ key, order: readOrder(key) }));
  const order = saved.key === key ? saved.order : readOrder(key);
  const rank = new Map(order.map((id, index) => [id, index]));
  const ordered = [...reports].sort(
    (a, b) => (rank.get(a.id) ?? Infinity) - (rank.get(b.id) ?? Infinity),
  );
  const [announcement, setAnnouncement] = useState("");
  const positions = useRef(new Map());
  const orderKey = ordered.map((item) => item.id).join("|");
  useEffect(() => {
    const changed = (event) => {
      if (event.key === key || event.key === null)
        setSaved({ key, order: readOrder(key) });
    };
    window.addEventListener("storage", changed);
    return () => window.removeEventListener("storage", changed);
  }, [key]);
  const move = (id, targetId, after = false) => {
    if (id === targetId || !reports.some((item) => item.id === id)) return;
    const next = ordered.map((item) => item.id).filter((item) => item !== id);
    const index = next.indexOf(targetId);
    if (index < 0) return;
    next.splice(index + Number(after), 0, id);
    setSaved({ key, order: next });
    try {
      localStorage.setItem(key, JSON.stringify(next));
    } catch {
      /* Still usable for this tab. */
    }
    setAnnouncement(
      `Đã đưa ${reports.find((item) => item.id === id)?.file_name ?? "tài liệu"} đến vị trí ${next.indexOf(id) + 1} trong dự án.`,
    );
  };
  useLayoutEffect(() => {
    const next = new Map();
    const containerTop = listRef.current?.getBoundingClientRect().top ?? 0;
    for (const node of listRef.current?.querySelectorAll(
      ":scope > [data-report-id]",
    ) ?? []) {
      const top = node.getBoundingClientRect().top - containerTop;
      const previous = positions.current.get(node.dataset.reportId);
      next.set(node.dataset.reportId, top);
      if (
        previous != null &&
        previous !== top &&
        !window.matchMedia?.("(prefers-reduced-motion: reduce)").matches
      ) {
        node.getAnimations?.().forEach((animation) => animation.cancel());
        node.animate?.(
          [{ translate: `0 ${previous - top}px` }, { translate: "0 0" }],
          { duration: 200, easing: "cubic-bezier(.2,.8,.2,1)" },
        );
      }
    }
    positions.current = next;
  }, [key, orderKey]);
  return { ordered, move, announcement };
}
