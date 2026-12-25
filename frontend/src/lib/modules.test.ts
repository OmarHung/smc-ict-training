import { describe, expect, test } from "vitest";

import type { ModuleInfo } from "@/types/system";

import { countAvailableModules, sortModulesByPhase } from "./modules";

const MODULES: readonly ModuleInfo[] = [
  { key: "backtesting", name: "Backtesting", phase: 6, status: "planned" },
  { key: "foundation", name: "Project Foundation", phase: 1, status: "available" },
  { key: "market_data", name: "Market Data Engine", phase: 2, status: "in_progress" },
];

describe("sortModulesByPhase", () => {
  test("orders modules by ascending phase", () => {
    const sorted = sortModulesByPhase(MODULES);

    expect(sorted.map((module) => module.phase)).toEqual([1, 2, 6]);
  });

  test("does not mutate the list it was given", () => {
    const original = [...MODULES];

    sortModulesByPhase(MODULES);

    expect(MODULES).toEqual(original);
  });
});

describe("countAvailableModules", () => {
  test("counts only modules that are available", () => {
    expect(countAvailableModules(MODULES)).toBe(1);
  });

  test("returns zero for an empty list", () => {
    expect(countAvailableModules([])).toBe(0);
  });
});
