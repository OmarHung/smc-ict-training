import type { ModuleInfo } from "@/types/system";

/** 依 phase 由小到大排列；不改動原本的陣列。 */
export function sortModulesByPhase(modules: readonly ModuleInfo[]): ModuleInfo[] {
  return [...modules].sort((a, b) => a.phase - b.phase);
}

/** 已經上線的模組數量，由清單本身算出來，不另外寫死。 */
export function countAvailableModules(modules: readonly ModuleInfo[]): number {
  return modules.filter((module) => module.status === "available").length;
}
