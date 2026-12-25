import { useEffect, useRef } from "react";
import { useQuery, useQueryClient, type UseQueryResult } from "@tanstack/react-query";

import { getAnalysisRun, getAnalysisRuns } from "@/services/analysisApi";
import type {
  AnalysisRun,
  AnalysisRunDetail,
  AnalysisRunStatus,
  SnapshotTarget,
} from "@/types/analysis";

/** 分析功能各個查詢的 key，重新整理與失效時共用。 */
export const ANALYSIS_QUERY_KEYS = {
  runs: ["analysis", "runs"],
  /** 狀態是 key 的一部分：清單顯示分析換了狀態時，明細會重新取得。 */
  run: (run: Pick<AnalysisRun, "id" | "status">) => ["analysis", "run", run.id, run.status],
  /** 所有標的的快照。 */
  snapshots: ["analysis", "snapshot"],
  snapshot: (target: SnapshotTarget) => ["analysis", "snapshot", target.exchange, target.symbol],
  /** K 線圖上所有的分析疊加。 */
  overlays: ["analysis", "overlay"],
} as const;

/** 有分析還在進行時的輪詢間隔。 */
export const ANALYSIS_RUNS_ACTIVE_POLL_INTERVAL_MS = 2_000;

/** 全部結束後每分鐘更新一次，只用來發現其他來源（CLI、其他分頁）建立的分析。 */
export const ANALYSIS_REFRESH_INTERVAL_MS = 60_000;

/** 取得失敗時改用較短的間隔，後端恢復後畫面會自己跟上。 */
export const ANALYSIS_RETRY_INTERVAL_MS = 10_000;

const ACTIVE_STATUSES: ReadonlySet<AnalysisRunStatus> = new Set(["pending", "running"]);

/** 清單裡是否還有等待中或執行中的分析。 */
export function hasActiveAnalysisRuns(runs: readonly AnalysisRun[] | undefined): boolean {
  return runs?.some((run) => ACTIVE_STATUSES.has(run.status)) ?? false;
}

/** 下一次更新的間隔：有分析在進行就每 2 秒輪詢，否則每分鐘一次；失敗時用重試的間隔。 */
export function getAnalysisRunsRefetchInterval(
  runs: readonly AnalysisRun[] | undefined,
  hasError: boolean,
): number {
  if (hasError) {
    return ANALYSIS_RETRY_INTERVAL_MS;
  }
  return hasActiveAnalysisRuns(runs)
    ? ANALYSIS_RUNS_ACTIVE_POLL_INTERVAL_MS
    : ANALYSIS_REFRESH_INTERVAL_MS;
}

/** 訂閱分析紀錄清單。不做自動重試：輪詢本身就是重試。 */
export function useAnalysisRuns(): UseQueryResult<AnalysisRun[]> {
  return useQuery({
    queryKey: ANALYSIS_QUERY_KEYS.runs,
    queryFn: ({ signal }) => getAnalysisRuns(signal),
    refetchInterval: (query) =>
      getAnalysisRunsRefetchInterval(query.state.data, query.state.status === "error"),
    retry: false,
  });
}

/**
 * 單一分析的完整紀錄（含設定）。完成之後內容不再變動，所以不輪詢；
 * 清單裡的狀態改變時（等待中 → 執行中 → 完成）會以新的 key 重新取得。
 */
export function useAnalysisRun(
  run: Pick<AnalysisRun, "id" | "status">,
): UseQueryResult<AnalysisRunDetail> {
  return useQuery({
    queryKey: ANALYSIS_QUERY_KEYS.run(run),
    queryFn: ({ signal }) => getAnalysisRun(run.id, signal),
    staleTime: Number.POSITIVE_INFINITY,
    retry: false,
  });
}

/** 分析完成後，內容會跟著改變的查詢：它們讀的是「最新完成的分析」。 */
const QUERIES_CHANGED_BY_ANALYSIS = [
  ANALYSIS_QUERY_KEYS.snapshots,
  ANALYSIS_QUERY_KEYS.overlays,
] as const;

/** 分析從「進行中」變成「全部結束」時，重新取得快照與圖表上的疊加。 */
export function useRefreshWhenAnalysisSettles(isAnalysisActive: boolean): void {
  const queryClient = useQueryClient();
  const wasActive = useRef(false);

  useEffect(() => {
    const hasJustSettled = wasActive.current && !isAnalysisActive;
    wasActive.current = isAnalysisActive;
    if (!hasJustSettled) {
      return;
    }
    for (const queryKey of QUERIES_CHANGED_BY_ANALYSIS) {
      void queryClient.invalidateQueries({ queryKey });
    }
  }, [isAnalysisActive, queryClient]);
}
