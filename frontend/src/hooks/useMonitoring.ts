import {
  keepPreviousData,
  useMutation,
  useQuery,
  type UseMutationResult,
  type UseQueryResult,
} from "@tanstack/react-query";

import type { PageMeta } from "@/lib/pagination";
import type { ApiResult } from "@/services/apiClient";
import {
  acknowledgeAlert,
  getModelDrift,
  getMonitoring,
  getPatternHealth,
  getResolvedAlerts,
  sendTestNotification,
} from "@/services/monitoringApi";
import type {
  ModelDriftReport,
  MonitoringAlert,
  MonitoringOverview,
  PatternHealth,
} from "@/types/monitoring";

import { useCommand } from "./useAgents";

export const MONITORING_QUERY_KEYS = {
  all: ["monitoring"],
  overview: ["monitoring", "overview"],
  patterns: ["monitoring", "patterns"],
  models: ["monitoring", "models"],
  resolved: (offset: number) => ["monitoring", "resolved", offset],
} as const;

/** 檢查每幾分鐘才跑一次，一分鐘問一次就夠了。 */
export const MONITORING_POLL_INTERVAL_MS = 60_000;

/** 每一頁的狀態列都會用到，所以每一頁都看得到新的警示。 */
export function useMonitoring(): UseQueryResult<MonitoringOverview> {
  return useQuery({
    queryKey: MONITORING_QUERY_KEYS.overview,
    queryFn: ({ signal }) => getMonitoring(signal),
    refetchInterval: MONITORING_POLL_INTERVAL_MS,
    retry: false,
  });
}

/** 每週才更新一次，不需要定時重新讀取。 */
export function usePatternHealth(): UseQueryResult<PatternHealth[]> {
  return useQuery({
    queryKey: MONITORING_QUERY_KEYS.patterns,
    queryFn: ({ signal }) => getPatternHealth(signal),
    retry: false,
  });
}

/** 每週才更新一次，不需要定時重新讀取。 */
export function useModelDrift(): UseQueryResult<ModelDriftReport | null> {
  return useQuery({
    queryKey: MONITORING_QUERY_KEYS.models,
    queryFn: ({ signal }) => getModelDrift(signal),
    retry: false,
  });
}

export function useResolvedAlerts(
  offset: number,
): UseQueryResult<ApiResult<MonitoringAlert[], PageMeta>> {
  return useQuery({
    queryKey: MONITORING_QUERY_KEYS.resolved(offset),
    queryFn: ({ signal }) => getResolvedAlerts(offset, signal),
    placeholderData: keepPreviousData,
    refetchInterval: MONITORING_POLL_INTERVAL_MS,
    retry: false,
  });
}

export function useAcknowledgeAlert(): UseMutationResult<MonitoringAlert, Error, string> {
  return useCommand(acknowledgeAlert, MONITORING_QUERY_KEYS.all);
}

export function useTestNotification(): UseMutationResult<{ sent: boolean }, Error, void> {
  return useMutation({ mutationFn: sendTestNotification });
}
