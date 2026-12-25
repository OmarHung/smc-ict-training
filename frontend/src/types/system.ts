import { z } from "zod";

/** `GET /api/v1/health` 與 `GET /api/v1/system/info` 的資料契約。 */

export const overallStatusSchema = z.enum(["ok", "degraded", "down"]);
export const componentStatusSchema = z.enum(["ok", "down"]);
export const moduleStatusSchema = z.enum(["available", "in_progress", "planned"]);

export const componentHealthSchema = z.object({
  status: componentStatusSchema,
  detail: z.string(),
  latency_ms: z.number().nullable(),
});

export const healthReportSchema = z.object({
  status: overallStatusSchema,
  version: z.string(),
  environment: z.string(),
  timestamp: z.string(),
  // components 的 key 之後可能增加，因此用 record 而不是固定欄位。
  components: z.record(z.string(), componentHealthSchema),
});

export const moduleInfoSchema = z.object({
  key: z.string(),
  name: z.string(),
  phase: z.number().int(),
  status: moduleStatusSchema,
});

export const systemInfoSchema = z.object({
  app_name: z.string(),
  version: z.string(),
  environment: z.string(),
  live_trading_enabled: z.boolean(),
  default_exchange: z.string(),
  default_symbols: z.array(z.string()),
  default_timeframes: z.array(z.string()),
  modules: z.array(moduleInfoSchema),
});

export type OverallStatus = z.infer<typeof overallStatusSchema>;
export type ComponentStatus = z.infer<typeof componentStatusSchema>;
export type ModuleStatus = z.infer<typeof moduleStatusSchema>;
export type ComponentHealth = z.infer<typeof componentHealthSchema>;
export type HealthReport = z.infer<typeof healthReportSchema>;
export type ModuleInfo = z.infer<typeof moduleInfoSchema>;
export type SystemInfo = z.infer<typeof systemInfoSchema>;
