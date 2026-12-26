import { useMutation, useQueryClient, type UseMutationResult } from "@tanstack/react-query";

import { replaceById } from "@/lib/collections";
import { stopPaperTrading, type PaperCommandResult } from "@/services/paperTradingApi";
import type { PaperSession, PaperSessionDetail } from "@/types/paperTrading";

import { PAPER_QUERY_KEYS } from "./usePaperTrading";

/**
 * 要求停止一個模擬交易帳戶（傳入帳戶的 id）。
 * 成功後先把後端回傳的狀態（停止中）放進清單與那個帳戶的內容，畫面立刻看得到。
 * 不論成功或失敗都向後端要一次最新的清單與那個帳戶：被拒絕時（例如其實已經結束），畫面要反映實際的狀態。
 */
export function useStopPaperTrading(): UseMutationResult<PaperCommandResult, Error, string> {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: stopPaperTrading,
    onSuccess: ({ data: stopped }) => {
      queryClient.setQueryData<PaperSession[]>(PAPER_QUERY_KEYS.sessions, (current) =>
        replaceById(current, stopped),
      );
      queryClient.setQueryData<PaperSessionDetail>(
        PAPER_QUERY_KEYS.session(stopped.id),
        (current) => (current === undefined ? current : { ...current, ...stopped }),
      );
    },
    onSettled: (_data, _error, sessionId) => {
      void queryClient.invalidateQueries({ queryKey: PAPER_QUERY_KEYS.sessions });
      void queryClient.invalidateQueries({ queryKey: PAPER_QUERY_KEYS.session(sessionId) });
    },
  });
}
