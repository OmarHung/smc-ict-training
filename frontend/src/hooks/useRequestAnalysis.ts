import { useMutation, useQueryClient, type UseMutationResult } from "@tanstack/react-query";

import { prependById } from "@/lib/collections";
import { requestAnalysis } from "@/services/analysisApi";
import type { AnalysisRequest, AnalysisRun } from "@/types/analysis";

import { ANALYSIS_QUERY_KEYS } from "./useAnalysisRuns";

/**
 * 建立分析。成功後先把後端回傳的分析放進清單（此時還是等待中，輪詢會立刻加快）。
 * 不論成功或失敗都向後端要一次最新的清單：派送失敗（503 DISPATCH_FAILED）時，
 * 分析其實已經建立並被標成失敗，清單要看得到它們。
 */
export function useRequestAnalysis(): UseMutationResult<AnalysisRun[], Error, AnalysisRequest> {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: requestAnalysis,
    onSuccess: (created) => {
      queryClient.setQueryData<AnalysisRun[]>(ANALYSIS_QUERY_KEYS.runs, (current) =>
        prependById(current, created),
      );
    },
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: ANALYSIS_QUERY_KEYS.runs });
    },
  });
}
