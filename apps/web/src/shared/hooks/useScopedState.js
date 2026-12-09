import { useCallback, useRef, useState } from "react";

/** Hide the old identity immediately and ignore callbacks from an old scope. */
export function useScopedState(scope, initialize) {
  const initial = useRef(null);
  if (initial.current?.scope !== scope) initial.current = { scope, value: typeof initialize === "function" ? initialize() : initialize };
  const active = useRef(scope);
  active.current = scope;
  const [state, setState] = useState(initial.current);
  // Reset before commit, so a late effect cannot erase a new interaction and
  // A -> B -> A cannot revive the state left in A before the transition.
  if (state.scope !== scope) setState(initial.current);
  const set = useCallback((update) => {
    if (active.current !== scope) return;
    setState((current) => {
      if (active.current !== scope) return current;
      const before = current.scope === scope ? current.value : initial.current.value;
      const value = typeof update === "function" ? update(before) : update;
      return current.scope === scope && Object.is(value, before) ? current : { scope, value };
    });
  }, [scope]);
  return [state.scope === scope ? state.value : initial.current.value, set];
}
