import { useMutation, useQueryClient, type UseMutationResult } from "@tanstack/react-query";

import { replaceById } from "@/lib/collections";
import { retryAnalysisRun } from "@/services/analysisApi";
import type { AnalysisRun } from "@/types/analysis";

import { ANALYSIS_QUERY_KEYS } from "./useAnalysisRuns";

/**
 * 重新執行一次沒有完成的分析（傳入分析的 id）。
 * 成功後先把後端回傳的內容放進清單（失敗的分析此時回到等待中，輪詢會立刻加快）。
 * 不論成功或失敗都向後端要一次最新的清單：被拒絕時（例如分析其實已經完成），清單要反映實際的狀態。
 */
export function useRetryAnalysis(): UseMutationResult<AnalysisRun, Error, string> {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: retryAnalysisRun,
    onSuccess: (retried) => {
      queryClient.setQueryData<AnalysisRun[]>(ANALYSIS_QUERY_KEYS.runs, (current) =>
        replaceById(current, retried),
      );
    },
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: ANALYSIS_QUERY_KEYS.runs });
    },
  });
}
