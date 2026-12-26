import { useMutation, useQueryClient, type UseMutationResult } from "@tanstack/react-query";

import { replaceById } from "@/lib/collections";
import { retryBacktest } from "@/services/backtestApi";
import type { BacktestJob } from "@/types/backtest";

import { BACKTEST_QUERY_KEYS } from "./useBacktests";

/**
 * 重新執行一次沒有完成的回測（傳入工作的 id）。
 * 成功後先把後端回傳的內容放進清單（失敗的工作此時回到等待中，輪詢會立刻加快）。
 * 不論成功或失敗都向後端要一次最新的清單與那個回測的明細：
 * 被拒絕時（例如回測其實已經完成），畫面要反映實際的狀態。
 */
export function useRetryBacktest(): UseMutationResult<BacktestJob, Error, string> {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: retryBacktest,
    onSuccess: (retried) => {
      queryClient.setQueryData<BacktestJob[]>(BACKTEST_QUERY_KEYS.jobs, (current) =>
        replaceById(current, retried),
      );
    },
    onSettled: (_data, _error, jobId) => {
      void queryClient.invalidateQueries({ queryKey: BACKTEST_QUERY_KEYS.jobs });
      void queryClient.invalidateQueries({ queryKey: BACKTEST_QUERY_KEYS.detail(jobId) });
    },
  });
}
