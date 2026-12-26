import type { ReviewSet } from "@/types/agents";
import type { AnalysisRunStatus } from "@/types/analysis";
import type { BacktestJobStatus } from "@/types/backtest";
import type { DatasetStatus } from "@/types/dataset";
import type { QualityStatus, SyncJobStatus } from "@/types/market";
import type { KnowledgeStatus } from "@/types/knowledge";
import type { ReflectionReviewStatus } from "@/types/memory";
import type { PaperStatus } from "@/types/paperTrading";
import type {
  ComponentStatus,
  HealthReport,
  ModuleStatus,
  OverallStatus,
} from "@/types/system";
import type { TrainingJobStatus } from "@/types/training";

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

/** 資料品質：有缺漏、重複或早該收盤卻還沒確認的 K 線是警告，來源資料有被拒絕的 K 線才算失敗。 */
export const QUALITY_STATUS_PRESENTATION: Record<QualityStatus, StatusPresentation> = {
  pass: { label: "通過", tone: "positive" },
  warn: { label: "警告", tone: "warning" },
  fail: { label: "失敗", tone: "negative" },
};

/** 同步工作：還在進行的用中性色與琥珀色，綠與紅只留給已經有結果的工作。 */
export const SYNC_JOB_STATUS_PRESENTATION: Record<SyncJobStatus, StatusPresentation> = {
  pending: { label: "等待中", tone: "muted" },
  running: { label: "執行中", tone: "warning" },
  succeeded: { label: "完成", tone: "positive" },
  failed: { label: "失敗", tone: "negative" },
};

/** 分析與同步工作是同一種背景工作（backend/app/core/jobs.py），狀態的呈現方式也相同。 */
export const ANALYSIS_RUN_STATUS_PRESENTATION: Record<AnalysisRunStatus, StatusPresentation> =
  SYNC_JOB_STATUS_PRESENTATION;

/** 資料集的建置也是同一種背景工作，狀態的呈現方式相同。 */
export const DATASET_STATUS_PRESENTATION: Record<DatasetStatus, StatusPresentation> =
  SYNC_JOB_STATUS_PRESENTATION;

/** 模型訓練也是同一種背景工作，狀態的呈現方式相同。 */
export const TRAINING_JOB_STATUS_PRESENTATION: Record<TrainingJobStatus, StatusPresentation> =
  SYNC_JOB_STATUS_PRESENTATION;

/** 回測也是同一種背景工作，狀態的呈現方式相同。 */
export const BACKTEST_JOB_STATUS_PRESENTATION: Record<BacktestJobStatus, StatusPresentation> =
  SYNC_JOB_STATUS_PRESENTATION;

/**
 * 模擬交易帳戶：還在進行的用琥珀色，已經停止的是中性色（停止不是成果也不是異常），
 * 紅色只留給不能繼續的帳戶。這裡不用綠色：進行中不代表策略有賺錢。
 */
export const PAPER_STATUS_PRESENTATION: Record<PaperStatus, StatusPresentation> = {
  running: { label: "進行中", tone: "warning" },
  stopping: { label: "停止中", tone: "warning" },
  stopped: { label: "已停止", tone: "neutral" },
  failed: { label: "失敗", tone: "negative" },
};

/** LLM 的審查、評估與反思是背景工作；旁觀另外有「旁觀中」與「已停止」。 */
export const AGENT_STATUS_PRESENTATION: Record<ReviewSet["status"], StatusPresentation> = {
  ...SYNC_JOB_STATUS_PRESENTATION,
  observing: { label: "旁觀中", tone: "warning" },
  stopped: { label: "已停止", tone: "neutral" },
};

/** 知識來源：核准只代表可以被檢索，不代表內容正確，所以不用綠色。 */
export const KNOWLEDGE_STATUS_PRESENTATION: Record<KnowledgeStatus, StatusPresentation> = {
  pending: { label: "等待審核", tone: "warning" },
  approved: { label: "已核准", tone: "neutral" },
  revoked: { label: "已撤回", tone: "muted" },
};

/** 反思草稿的人工審核。 */
export const REFLECTION_REVIEW_PRESENTATION: Record<ReflectionReviewStatus, StatusPresentation> = {
  draft: { label: "等待審核", tone: "warning" },
  approved: { label: "已核准", tone: "neutral" },
  rejected: { label: "已退回", tone: "muted" },
  revoked: { label: "已撤回", tone: "muted" },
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
