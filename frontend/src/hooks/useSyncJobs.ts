import { useEffect, useRef } from "react";
import { useQuery, useQueryClient, type UseQueryResult } from "@tanstack/react-query";

import { getSyncJobs } from "@/services/marketApi";
import type { SyncJob, SyncJobStatus } from "@/types/market";

import {
  MARKET_QUERY_KEYS,
  MARKET_REFRESH_INTERVAL_MS,
  MARKET_RETRY_INTERVAL_MS,
} from "./useMarketData";

/** 有工作還在進行時的輪詢間隔。 */
export const SYNC_JOBS_ACTIVE_POLL_INTERVAL_MS = 2_000;

/**
 * 後端的 `GET /market/coverage` 有 15 秒的伺服器端快取：同步剛結束時拿到的可能還是舊數字。
 * 等超過這段時間再取一次，畫面才會跟上新的筆數。
 */
export const COVERAGE_RECHECK_DELAY_MS = 16_000;

const ACTIVE_STATUSES: ReadonlySet<SyncJobStatus> = new Set(["pending", "running"]);

/** 同步工作完成後，內容會跟著改變的查詢。 */
const QUERIES_CHANGED_BY_SYNC = [
  MARKET_QUERY_KEYS.coverage,
  MARKET_QUERY_KEYS.qualityReports,
  MARKET_QUERY_KEYS.symbols,
] as const;

/** 清單裡是否還有等待中或執行中的工作。 */
export function hasActiveSyncJobs(jobs: readonly SyncJob[] | undefined): boolean {
  return jobs?.some((job) => ACTIVE_STATUSES.has(job.status)) ?? false;
}

/**
 * 下一次更新的間隔：有工作在進行就每 2 秒輪詢；全部結束後回到每分鐘一次，
 * 只用來發現其他來源（排程、CLI）建立的新工作。
 */
export function getSyncJobsRefetchInterval(
  jobs: readonly SyncJob[] | undefined,
  hasError: boolean,
): number {
  if (hasError) {
    return MARKET_RETRY_INTERVAL_MS;
  }
  return hasActiveSyncJobs(jobs) ? SYNC_JOBS_ACTIVE_POLL_INTERVAL_MS : MARKET_REFRESH_INTERVAL_MS;
}

/** 訂閱同步工作清單。不做自動重試：輪詢本身就是重試。 */
export function useSyncJobs(): UseQueryResult<SyncJob[]> {
  return useQuery({
    queryKey: MARKET_QUERY_KEYS.syncJobs,
    queryFn: ({ signal }) => getSyncJobs(signal),
    refetchInterval: (query) =>
      getSyncJobsRefetchInterval(query.state.data, query.state.status === "error"),
    retry: false,
  });
}

/**
 * 同步工作從「進行中」變成「全部結束」時，重新取得覆蓋範圍、品質報告與合約規格，
 * 因為這些內容就是同步工作寫進去的。覆蓋範圍在後端有短暫的快取，所以等快取過期之後再取一次。
 */
export function useRefreshWhenSyncSettles(isSyncActive: boolean): void {
  const queryClient = useQueryClient();
  const wasActive = useRef(false);

  useEffect(() => {
    const hasJustSettled = wasActive.current && !isSyncActive;
    wasActive.current = isSyncActive;
    if (!hasJustSettled) {
      return;
    }
    for (const queryKey of QUERIES_CHANGED_BY_SYNC) {
      void queryClient.invalidateQueries({ queryKey });
    }
    const timer = setTimeout(() => {
      void queryClient.invalidateQueries({ queryKey: MARKET_QUERY_KEYS.coverage });
    }, COVERAGE_RECHECK_DELAY_MS);
    return () => clearTimeout(timer);
  }, [isSyncActive, queryClient]);
}
