import { useMutation, useQueryClient, type UseMutationResult } from "@tanstack/react-query";

import { prependById } from "@/lib/collections";
import { startPaperTrading, type PaperCommandResult } from "@/services/paperTradingApi";
import type { PaperSession, PaperStartRequest } from "@/types/paperTrading";

import { PAPER_QUERY_KEYS } from "./usePaperTrading";

/**
 * 開始模擬交易。成功後先把後端回傳的帳戶放進清單（此時還沒處理過任何一根 K 線）。
 * 不論成功或失敗都向後端要一次最新的清單：被拒絕時（例如同名的已經在進行），清單要反映實際的狀態。
 */
export function useStartPaperTrading(): UseMutationResult<
  PaperCommandResult,
  Error,
  PaperStartRequest
> {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: startPaperTrading,
    onSuccess: ({ data: created }) => {
      queryClient.setQueryData<PaperSession[]>(PAPER_QUERY_KEYS.sessions, (current) =>
        prependById(current, [created]),
      );
    },
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: PAPER_QUERY_KEYS.sessions });
    },
  });
}
