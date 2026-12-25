import { useQuery, type UseQueryResult } from "@tanstack/react-query";

import { getHealth } from "@/services/systemApi";
import type { HealthReport } from "@/types/system";

export const HEALTH_QUERY_KEY = ["system", "health"] as const;

/** Health 每 10 秒輪詢一次。 */
export const HEALTH_POLL_INTERVAL_MS = 10_000;

/**
 * 訂閱系統的 readiness 狀態。
 * 不做自動重試：輪詢本身就是重試，失敗時要立刻讓畫面顯示離線。
 */
export function useHealth(): UseQueryResult<HealthReport> {
  return useQuery({
    queryKey: HEALTH_QUERY_KEY,
    queryFn: ({ signal }) => getHealth(signal),
    refetchInterval: HEALTH_POLL_INTERVAL_MS,
    retry: false,
  });
}
