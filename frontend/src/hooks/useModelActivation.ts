import { useMutation, useQueryClient, type UseMutationResult } from "@tanstack/react-query";

import { activateModel, deactivateModel } from "@/services/trainingApi";
import type { ModelDetail } from "@/types/training";

import { TRAINING_QUERY_KEYS } from "./useTraining";

type ActivationMutation = UseMutationResult<ModelDetail, Error, string>;

/**
 * 啟用與停用共用的流程（傳入模型的 id）。成功後先把後端回傳的明細放進快取，畫面立刻反映新的狀態。
 * 不論成功或失敗都重新取得所有模型清單與明細：啟用會同時停用同一種原本使用中的模型；
 * 被拒絕時（例如其他人已經啟用或停用過），畫面也要回到後端實際的狀態。
 */
function useActivationMutation(
  mutationFn: (modelId: string) => Promise<ModelDetail>,
): ActivationMutation {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn,
    onSuccess: (model) => {
      queryClient.setQueryData<ModelDetail>(TRAINING_QUERY_KEYS.model(model.id), model);
    },
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: TRAINING_QUERY_KEYS.modelLists });
      void queryClient.invalidateQueries({ queryKey: TRAINING_QUERY_KEYS.modelDetails });
    },
  });
}

/** 把模型設為使用中。後端每次都重新檢查啟用門檻，沒有通過就拒絕（409 MODEL_GATES_FAILED）。 */
export function useActivateModel(): ActivationMutation {
  return useActivationMutation(activateModel);
}

/** 停用使用中的模型。 */
export function useDeactivateModel(): ActivationMutation {
  return useActivationMutation(deactivateModel);
}
