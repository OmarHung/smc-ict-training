import { z } from "zod";

import type { PageMeta } from "@/lib/pagination";
import {
  alertPageMetaSchema,
  monitoringAlertSchema,
  monitoringOverviewSchema,
  type MonitoringAlert,
  type MonitoringOverview,
} from "@/types/monitoring";

import { apiRequest, apiRequestWithMeta, type ApiResult } from "./apiClient";

const MONITORING_PATH = "/api/v1/monitoring";

/** 已經恢復的警示一頁幾筆。 */
export const RESOLVED_PAGE_SIZE = 20;

/** 每一項檢查的結果與進行中的警示。 */
export function getMonitoring(signal?: AbortSignal): Promise<MonitoringOverview> {
  return apiRequest(MONITORING_PATH, monitoringOverviewSchema, { signal });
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
