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

export const alertPageMetaSchema = z.object({
  total: z.number().int(),
  limit: z.number().int(),
  offset: z.number().int(),
});

export type MonitoringCheck = z.infer<typeof monitoringCheckSchema>;
export type MonitoringAlert = z.infer<typeof monitoringAlertSchema>;
export type MonitoringOverview = z.infer<typeof monitoringOverviewSchema>;
