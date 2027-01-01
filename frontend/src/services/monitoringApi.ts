import { z } from "zod";

import type { PageMeta } from "@/lib/pagination";
import {
  alertPageMetaSchema,
  modelDriftReportSchema,
  monitoringAlertSchema,
  monitoringOverviewSchema,
  patternHealthSchema,
  type ModelDriftReport,
  type MonitoringAlert,
  type MonitoringOverview,
  type PatternHealth,
} from "@/types/monitoring";

import { apiRequest, apiRequestWithMeta, type ApiResult } from "./apiClient";

const MONITORING_PATH = "/api/v1/monitoring";

/** 已經恢復的警示一頁幾筆。 */
export const RESOLVED_PAGE_SIZE = 20;

/** 每一項檢查的結果與進行中的警示。 */
export function getMonitoring(signal?: AbortSignal): Promise<MonitoringOverview> {
  return apiRequest(MONITORING_PATH, monitoringOverviewSchema, { signal });
}

/** 每種型態最近兩年還準不準；還沒有算過時是空的。 */
export function getPatternHealth(signal?: AbortSignal): Promise<PatternHealth[]> {
  return apiRequest(`${MONITORING_PATH}/patterns`, z.array(patternHealthSchema), { signal });
}

/** 固定的模型最近的輸入與分數有沒有改變；還沒有算過時是 null。 */
export function getModelDrift(signal?: AbortSignal): Promise<ModelDriftReport | null> {
  return apiRequest(`${MONITORING_PATH}/models`, modelDriftReportSchema.nullable(), { signal });
}

export function getResolvedAlerts(
  offset: number,
  signal?: AbortSignal,
): Promise<ApiResult<MonitoringAlert[], PageMeta>> {
  const path = `${MONITORING_PATH}/alerts/resolved?limit=${RESOLVED_PAGE_SIZE}&offset=${offset}`;
  return apiRequestWithMeta(path, z.array(monitoringAlertSchema), alertPageMetaSchema, { signal });
}

/** 標示為看過了；問題還在時警示會留著。 */
export function acknowledgeAlert(id: string): Promise<MonitoringAlert> {
  const path = `${MONITORING_PATH}/alerts/${encodeURIComponent(id)}/acknowledge`;
  return apiRequest(path, monitoringAlertSchema, { method: "POST" });
}

/** 送出一則測試通知到使用者設定的 webhook。 */
export function sendTestNotification(): Promise<{ sent: boolean }> {
  return apiRequest(`${MONITORING_PATH}/test-notification`, z.object({ sent: z.boolean() }), {
    method: "POST",
  });
}
