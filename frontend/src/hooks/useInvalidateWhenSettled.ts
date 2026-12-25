import { useEffect, useRef } from "react";
import { useQueryClient, type QueryKey } from "@tanstack/react-query";

/**
 * 背景工作從「進行中」變成「全部結束」的那一刻，把讀取工作結果的查詢設成失效（各自重新取得）。
 * 工作開始、或一直沒有工作在進行時不做任何事。
 *
 * @param queryKeys 要設成失效的查詢；請傳入固定的陣列（模組層級的常數），不要每次渲染都建立新的
 */
export function useInvalidateWhenSettled(
  isActive: boolean,
  queryKeys: readonly QueryKey[],
): void {
  const queryClient = useQueryClient();
  const wasActive = useRef(false);

  useEffect(() => {
    const hasJustSettled = wasActive.current && !isActive;
    wasActive.current = isActive;
    if (!hasJustSettled) {
      return;
    }
    for (const queryKey of queryKeys) {
      void queryClient.invalidateQueries({ queryKey });
    }
  }, [isActive, queryClient, queryKeys]);
}
