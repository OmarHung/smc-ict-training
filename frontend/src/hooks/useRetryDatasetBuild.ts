import { useMutation, useQueryClient, type UseMutationResult } from "@tanstack/react-query";

import { replaceById } from "@/lib/collections";
import { retryDatasetBuild } from "@/services/datasetApi";
import type { DatasetVersion } from "@/types/dataset";

import { DATASET_QUERY_KEYS } from "./useDatasets";

/**
 * 重新執行一次沒有完成的建置（傳入版本的 id）。
 * 成功後先把後端回傳的內容放進清單（失敗的版本此時回到等待中，輪詢會立刻加快）。
 * 不論成功或失敗都向後端要一次最新的清單：被拒絕時（例如版本其實已經建好），清單要反映實際的狀態。
 */
export function useRetryDatasetBuild(): UseMutationResult<DatasetVersion, Error, string> {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: retryDatasetBuild,
    onSuccess: (retried) => {
      queryClient.setQueryData<DatasetVersion[]>(DATASET_QUERY_KEYS.versions, (current) =>
        replaceById(current, retried),
      );
    },
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: DATASET_QUERY_KEYS.versions });
    },
  });
}
