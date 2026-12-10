import { useCallback, useLayoutEffect, useMemo } from "react";
import { useScopedState } from "../../shared/hooks/useScopedState.js";
import { readerMemory } from "./readerMemory.js";

/** A route change keeps the draft in RAM; identity/deletion events revoke stale writers. */
export function useReaderDraft(report, owner = "anonymous") {
  const memory = useMemo(() => readerMemory(owner, report), [owner, report?.sessionId, report?.id, report?.version_id, report?.document_version_id]);
  const [question, update] = useScopedState(memory.scope, () => memory.read().draft ?? "");
  const holder = useMemo(() => ({ value: question }), [memory]);
  holder.value = question;
  useLayoutEffect(() => () => { memory.patch({ draft: holder.value }); }, [memory, holder]);
  const setQuestion = useCallback((text) => { memory.patch({ draft: text }); update(text); }, [memory, update]);
  return { question, setQuestion, memory, scope: memory.scope };
}
