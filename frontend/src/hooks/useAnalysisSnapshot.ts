import { skipToken, useQuery, type UseQueryResult } from "@tanstack/react-query";

import { getSnapshot } from "@/services/analysisApi";
import type { Snapshot, SnapshotTarget } from "@/types/analysis";

import { ANALYSIS_QUERY_KEYS, ANALYSIS_REFRESH_INTERVAL_MS } from "./useAnalysisRuns";

/** 還沒選標的時使用的 key：不會有請求，只是讓查詢有固定的位置。 */
const NO_TARGET_QUERY_KEY = [...ANALYSIS_QUERY_KEYS.snapshots, "none"] as const;

/**
 * 一個標的的多時間框架快照；還沒選標的（`null`）時不發出請求。
 * 快照只在分析完成時改變（那時會被設成失效並重新取得），平常每分鐘更新一次即可。
 * 不自動重試：還沒有完成的分析時後端回 404，重試不會有不同的結果。
 */
export function useAnalysisSnapshot(target: SnapshotTarget | null): UseQueryResult<Snapshot> {
  return useQuery({
    queryKey: target === null ? NO_TARGET_QUERY_KEY : ANALYSIS_QUERY_KEYS.snapshot(target),
    queryFn: target === null ? skipToken : ({ signal }) => getSnapshot(target, signal),
    refetchInterval: ANALYSIS_REFRESH_INTERVAL_MS,
    staleTime: ANALYSIS_REFRESH_INTERVAL_MS,
    retry: false,
  });
}
