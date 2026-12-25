import {
  healthReportSchema,
  systemInfoSchema,
  type HealthReport,
  type SystemInfo,
} from "@/types/system";

import { apiRequest } from "./apiClient";

/** Readiness：後端實際檢查資料庫、migration、Redis 與 worker 之後的結果。 */
export function getHealth(signal?: AbortSignal): Promise<HealthReport> {
  return apiRequest("/api/v1/health", healthReportSchema, { signal });
}

/** 系統設定摘要與各模組的實作狀態。 */
export function getSystemInfo(signal?: AbortSignal): Promise<SystemInfo> {
  return apiRequest("/api/v1/system/info", systemInfoSchema, { signal });
}
