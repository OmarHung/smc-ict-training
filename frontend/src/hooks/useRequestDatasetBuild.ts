import { useMutation, useQueryClient, type UseMutationResult } from "@tanstack/react-query";

import { prependById } from "@/lib/collections";
import { requestDatasetBuild } from "@/services/datasetApi";
import type { DatasetBuildRequest, DatasetVersion } from "@/types/dataset";

import { DATASET_QUERY_KEYS } from "./useDatasets";

/**
 * 建立資料集的新版本。成功後先把後端回傳的版本放進清單（此時還是等待中，輪詢會立刻加快）。
 * 不論成功或失敗都向後端要一次最新的清單：派送失敗（503 DISPATCH_FAILED）時，
 * 版本其實已經建立並被標成失敗，清單要看得到它。
 */
export function useRequestDatasetBuild(): UseMutationResult<
  DatasetVersion,
  Error,
  DatasetBuildRequest
> {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: requestDatasetBuild,
    onSuccess: (created) => {
      queryClient.setQueryData<DatasetVersion[]>(DATASET_QUERY_KEYS.versions, (current) =>
        prependById(current, [created]),
      );
    },
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: DATASET_QUERY_KEYS.versions });
    },
  });
}
