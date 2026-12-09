/** @vitest-environment jsdom */
import { act, renderHook } from "@testing-library/react";
import { expect, it } from "vitest";
import { useScopedState } from "./useScopedState.js";

it("hides a previous account before effects and rejects its late callback", () => {
  const hook = renderHook(({ scope }) => useScopedState(scope, () => `initial-${scope}`), { initialProps: { scope: "a" } });
  const oldSet = hook.result.current[1];
  act(() => oldSet("private-a"));
  expect(hook.result.current[0]).toBe("private-a");
  hook.rerender({ scope: "b" });
  expect(hook.result.current[0]).toBe("initial-b");
  act(() => oldSet("late-a"));
  expect(hook.result.current[0]).toBe("initial-b");
  act(() => hook.result.current[1]((before) => `${before}-saved`));
  expect(hook.result.current[0]).toBe("initial-b-saved");
});

it("resets a scoped control when returning to a previously visited scope", () => {
  const hook = renderHook(({ scope }) => useScopedState(scope, false), { initialProps: { scope: "A" } });
  act(() => hook.result.current[1](true)); expect(hook.result.current[0]).toBe(true);
  hook.rerender({ scope: "B" }); expect(hook.result.current[0]).toBe(false);
  hook.rerender({ scope: "A" }); expect(hook.result.current[0]).toBe(false);
});
