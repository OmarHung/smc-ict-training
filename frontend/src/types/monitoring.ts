import { z } from "zod";

/** `/api/v1/monitoring` 的資料契約。 */

export const monitoringCheckSchema = z.object({
  name: z.string(),
  /** error：檢查本身沒有成功，不知道有沒有問題。 */
  status: z.enum(["ok", "problem", "error"]),
  checked_at: z.string(),
  subject_count: z.number().int(),
  finding_count: z.number().int(),
});

export const monitoringAlertSchema = z.object({
  id: z.string(),
  check_name: z.string(),
  code: z.string(),
  severity: z.enum(["warning", "critical"]),
  subject_type: z.string(),
  subject_id: z.string(),
  subject_name: z.string(),
  message: z.string(),
  first_seen_at: z.string(),
  last_seen_at: z.string(),
  resolved_at: z.string().nullable(),
  acknowledged_at: z.string().nullable(),
  notified_at: z.string().nullable(),
});

export const monitoringOverviewSchema = z.object({
  /** 最近一次檢查；從來沒有檢查過時是 null。 */
  checked_at: z.string().nullable(),
  /** 監控本身停了：這時沒有警示不代表沒有問題。 */
  is_stale: z.boolean(),
  interval_seconds: z.number(),
  review_trades: z.number().int(),
  notifications_enabled: z.boolean(),
  unacknowledged_count: z.number().int(),
  checks: z.array(monitoringCheckSchema),
  alerts: z.array(monitoringAlertSchema),
});

/** 一種型態最近兩年的準度；差距都是比例（0.05 = 5 個百分點）。 */
export const patternHealthSchema = z.object({
  pattern: z.string(),
  label: z.string(),
  timeframe: z.string(),
  as_of: z.string(),
  window_start: z.string(),
  status: z.enum(["holding", "unclear", "worse", "insufficient"]),
  event_count: z.number().int(),
  difference: z.number().nullable(),
  low: z.number().nullable(),
  high: z.number().nullable(),
  baseline_difference: z.number(),
  z_score: z.number().nullable(),
});

/** 輸入或分數和訓練期的比較；score 超過 limit 就是明顯不同。 */
const driftPartSchema = z.object({
  status: z.enum(["stable", "drifted", "insufficient", "not_checked"]),
  score: z.number().nullable(),
  limit: z.number().nullable(),
  changed: z.array(z.string()),
});

export const modelDriftSchema = z.object({
  key: z.string(),
  name: z.string(),
  window_start: z.string(),
  sample_count: z.number().int(),
  min_samples: z.number().int(),
  outside_count: z.number().int(),
  problems: z.array(z.string()),
  inputs: driftPartSchema,
  outputs: driftPartSchema,
  performance: z
    .object({ trades: z.number().int(), total_r: z.number(), decision: z.string().nullable() })
    .nullable(),
});

export const modelDriftReportSchema = z.object({
  as_of: z.string(),
  models: z.array(modelDriftSchema),
});

export const alertPageMetaSchema = z.object({
  total: z.number().int(),
  limit: z.number().int(),
  offset: z.number().int(),
});

export type MonitoringCheck = z.infer<typeof monitoringCheckSchema>;
export type MonitoringAlert = z.infer<typeof monitoringAlertSchema>;
export type PatternHealth = z.infer<typeof patternHealthSchema>;
export type DriftPart = z.infer<typeof driftPartSchema>;
export type ModelDrift = z.infer<typeof modelDriftSchema>;
export type ModelDriftReport = z.infer<typeof modelDriftReportSchema>;
export type MonitoringOverview = z.infer<typeof monitoringOverviewSchema>;
