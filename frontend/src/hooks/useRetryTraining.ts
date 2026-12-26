import { useMutation, useQueryClient, type UseMutationResult } from "@tanstack/react-query";

import { replaceById } from "@/lib/collections";
import { retryTraining } from "@/services/trainingApi";
import type { TrainingJob } from "@/types/training";

import { TRAINING_QUERY_KEYS } from "./useTraining";

/**
 * 重新執行一次沒有完成的訓練（傳入工作的 id）。
 * 成功後先把後端回傳的內容放進清單（失敗的工作此時回到等待中，輪詢會立刻加快）。
 * 不論成功或失敗都向後端要一次最新的清單：被拒絕時（例如訓練其實已經完成），清單要反映實際的狀態。
 */
export function useRetryTraining(): UseMutationResult<TrainingJob, Error, string> {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: retryTraining,
    onSuccess: (retried) => {
      queryClient.setQueryData<TrainingJob[]>(TRAINING_QUERY_KEYS.jobs, (current) =>
        replaceById(current, retried),
      );
    },
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: TRAINING_QUERY_KEYS.jobs });
    },
  });
}
