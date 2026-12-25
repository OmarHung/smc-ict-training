import type {
  ComponentStatus,
  HealthReport,
  ModuleStatus,
  OverallStatus,
} from "@/types/system";

import type { ResourceView } from "./resourceView";

/**
 * 狀態的語意色調。綠（positive）與紅（negative）只保留給正常 / 異常這類語意，
 * 模組的實作進度用中性色與琥珀色，避免與健康狀態混淆。
 */
export type StatusTone = "positive" | "warning" | "negative" | "neutral" | "muted";

export interface StatusPresentation {
  label: string;
  tone: StatusTone;
}

/** 畫面上的整體狀態：除了後端回報的三種，還有「連不上」與「還在檢查」。 */
export type SystemStatus = OverallStatus | "offline" | "checking";

export const SYSTEM_STATUS_PRESENTATION: Record<SystemStatus, StatusPresentation> = {
  ok: { label: "正常", tone: "positive" },
  degraded: { label: "部分異常", tone: "warning" },
  down: { label: "異常", tone: "negative" },
  offline: { label: "離線", tone: "negative" },
  checking: { label: "檢查中", tone: "muted" },
};

export const COMPONENT_STATUS_PRESENTATION: Record<ComponentStatus, StatusPresentation> = {
  ok: { label: "正常", tone: "positive" },
  down: { label: "異常", tone: "negative" },
};

export const MODULE_STATUS_PRESENTATION: Record<ModuleStatus, StatusPresentation> = {
  available: { label: "可用", tone: "neutral" },
  in_progress: { label: "開發中", tone: "warning" },
  planned: { label: "規劃中", tone: "muted" },
};

/** 連不上後端時一律視為離線，不沿用上一次成功的結果。 */
export function resolveSystemStatus(view: ResourceView<HealthReport>): SystemStatus {
  switch (view.kind) {
    case "loading":
      return "checking";
    case "error":
      return "offline";
    case "ready":
      return view.data.status;
  }
}
