import { useLayoutEffect, useRef, useState } from "react";

export const PROJECT_DRAG_TYPE = "application/x-sourcelens-project";
const EMPTY = { order: [], pinned: [] };
function readLayout(key) {
  try {
    const value = JSON.parse(localStorage.getItem(key));
    if (Array.isArray(value?.order) && Array.isArray(value?.pinned)) {
      return { order: [...new Set(value.order.filter((id) => typeof id === "string"))], pinned: [...new Set(value.pinned.filter((id) => typeof id === "string"))] };
    }
  } catch { /* Storage can be unavailable or contain an older value. */ }
  return EMPTY;
}

/** Browser-only presentation preferences; project membership never changes. */
export function useProjectLayout(groups, scope, listRef) {
  const key = `sourcelens-project-layout:${scope}`;
  const [saved, setSaved] = useState(() => ({ key, value: readLayout(key) }));
  const layout = saved.key === key ? saved.value : readLayout(key);
  const positions = useRef(new Map());
  const [announcement, setAnnouncement] = useState("");
  const all = groups ?? [];
  const rank = new Map(layout.order.map((id, index) => [id, index]));
  const ordered = [...all].sort((a, b) => Number(layout.pinned.includes(b.project.id)) - Number(layout.pinned.includes(a.project.id))
    || (rank.get(a.project.id) ?? 1e9) - (rank.get(b.project.id) ?? 1e9));
  const save = (value) => {
    setSaved({ key, value });
    try { localStorage.setItem(key, JSON.stringify(value)); } catch { /* Keep working in this tab. */ }
  };
  const pin = (id) => {
    const wasPinned = layout.pinned.includes(id);
    const order = [...all].sort((a, b) => (rank.get(a.project.id) ?? 1e9) - (rank.get(b.project.id) ?? 1e9)).map((item) => item.project.id);
    save({ order, pinned: wasPinned ? layout.pinned.filter((item) => item !== id) : [...layout.pinned, id] });
    setAnnouncement(`${wasPinned ? "Đã bỏ ghim" : "Đã ghim"} ${all.find((item) => item.project.id === id)?.project.name ?? "dự án"}`);
  };
  const move = (id, targetId, after = false) => {
    if (id === targetId || !all.some((item) => item.project.id === id)) return;
    if (layout.pinned.includes(id) !== layout.pinned.includes(targetId)) {
      setAnnouncement("Đổi thứ tự trong cùng nhóm ghim hoặc chưa ghim. Dùng menu để ghim hoặc bỏ ghim dự án.");
      return;
    }
    const order = ordered.map((item) => item.project.id).filter((item) => item !== id);
    const index = order.indexOf(targetId);
    if (index < 0) return;
    order.splice(index + Number(after), 0, id);
    save({ ...layout, order });
    setAnnouncement(`Đã đổi vị trí ${all.find((item) => item.project.id === id)?.project.name ?? "dự án"}`);
  };
  // FLIP: animate the distance between old and new layout without changing document flow.
  useLayoutEffect(() => {
    const next = new Map();
    for (const node of listRef.current?.querySelectorAll(":scope > [data-project-id]") ?? []) {
      const id = node.dataset.projectId;
      const top = node.getBoundingClientRect().top;
      const previous = positions.current.get(id);
      next.set(id, top);
      if (previous != null && previous !== top && !window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) {
        node.getAnimations?.().forEach((animation) => animation.cancel());
        node.animate?.([{ translate: `0 ${previous - top}px` }, { translate: "0 0" }], { duration: 220, easing: "cubic-bezier(.2,.8,.2,1)" });
      }
    }
    positions.current = next;
  });
  return { ordered, pinned: layout.pinned, pin, move, announcement };
}
