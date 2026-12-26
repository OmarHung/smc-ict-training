import { useMutation, useQueryClient, type UseMutationResult } from "@tanstack/react-query";

import { prependById } from "@/lib/collections";
import { requestTraining } from "@/services/trainingApi";
import type { TrainingJob, TrainingJobRequest } from "@/types/training";

import { TRAINING_QUERY_KEYS } from "./useTraining";

/**
 * 建立訓練工作。成功後先把後端回傳的工作放進清單（此時還是等待中，輪詢會立刻加快）。
 * 不論成功或失敗都向後端要一次最新的清單：派送失敗時工作其實已經建立並被標成失敗，清單要看得到它。
 */
export function useRequestTraining(): UseMutationResult<TrainingJob, Error, TrainingJobRequest> {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: requestTraining,
    onSuccess: (created) => {
      queryClient.setQueryData<TrainingJob[]>(TRAINING_QUERY_KEYS.jobs, (current) =>
        prependById(current, [created]),
      );
    },
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: TRAINING_QUERY_KEYS.jobs });
    },
  });
}
