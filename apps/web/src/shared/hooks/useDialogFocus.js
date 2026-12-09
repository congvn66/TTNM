import { useEffect, useRef } from "react";

const FOCUSABLE = "button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), a[href], [tabindex]:not([tabindex='-1'])";

/** Trap focus in the topmost modal, support Escape and return focus to its opener. */
export function useDialogFocus(open, { onClose, busy = false, initialFocus = null } = {}) {
  const panelRef = useRef(null);
  const latest = useRef({ onClose, busy });
  latest.current = { onClose, busy };
  useEffect(() => {
    if (!open) return undefined;
    const opener = document.activeElement;
    const frame = requestAnimationFrame(() => {
      const first = initialFocus?.current ?? panelRef.current?.querySelector("input, select, button");
      (first ?? panelRef.current)?.focus({ preventScroll: true });
    });
    const keys = (event) => {
      const panel = panelRef.current;
      if (!panel || [...document.querySelectorAll('[aria-modal="true"]')].at(-1) !== panel) return;
      if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); if (!latest.current.busy) latest.current.onClose?.(); }
      if (event.key === "Tab") {
        const items = [...panel.querySelectorAll(FOCUSABLE)].filter((item) => !item.closest("[hidden], [inert]"));
        if (!items.length) { event.preventDefault(); panel.focus(); return; }
        if (event.shiftKey && (document.activeElement === items[0] || !panel.contains(document.activeElement))) { event.preventDefault(); items.at(-1).focus(); }
        else if (!event.shiftKey && (document.activeElement === items.at(-1) || !panel.contains(document.activeElement))) { event.preventDefault(); items[0].focus(); }
      }
    };
    document.addEventListener("keydown", keys, true);
    return () => { cancelAnimationFrame(frame); document.removeEventListener("keydown", keys, true); if (opener?.isConnected) opener.focus?.({ preventScroll: true }); };
  }, [open]);
  return panelRef;
}
