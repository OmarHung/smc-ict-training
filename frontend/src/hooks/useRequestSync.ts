import { useMutation, useQueryClient, type UseMutationResult } from "@tanstack/react-query";

import { requestSync } from "@/services/marketApi";
import type { SyncJob, SyncRequest } from "@/types/market";

import { MARKET_QUERY_KEYS } from "./useMarketData";

/** 把剛建立的工作放到清單最前面；清單裡已經有的同一個工作以新的內容為準。 */
export function mergeCreatedJobs(
  current: readonly SyncJob[] | undefined,
  created: readonly SyncJob[],
): SyncJob[] {
  const createdIds = new Set(created.map((job) => job.id));
  const remaining = (current ?? []).filter((job) => !createdIds.has(job.id));
  return [...created, ...remaining];
}

/**
 * 建立同步工作。成功後先把後端回傳的工作放進清單（此時還是等待中，輪詢會立刻加快）。
 * 不論成功或失敗都向後端要一次最新的清單：派送失敗（503 DISPATCH_FAILED）時，
 * 工作其實已經建立並被標成失敗，清單要看得到它們。
 */
export function useRequestSync(): UseMutationResult<SyncJob[], Error, SyncRequest> {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: requestSync,
    onSuccess: (created) => {
      queryClient.setQueryData<SyncJob[]>(MARKET_QUERY_KEYS.syncJobs, (current) =>
        mergeCreatedJobs(current, created),
      );
    },
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: MARKET_QUERY_KEYS.syncJobs });
    },
  });
}
