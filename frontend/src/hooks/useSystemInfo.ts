import { useQuery, type UseQueryResult } from "@tanstack/react-query";

import { getSystemInfo } from "@/services/systemApi";
import type { SystemInfo } from "@/types/system";

export const SYSTEM_INFO_QUERY_KEY = ["system", "info"] as const;

/** 系統設定很少變動，正常情況下每分鐘更新一次即可。 */
export const SYSTEM_INFO_REFRESH_INTERVAL_MS = 60_000;

/** 取得失敗時改用較短的間隔，後端恢復後畫面會自己跟上。 */
export const SYSTEM_INFO_RETRY_INTERVAL_MS = 10_000;

/** 依照上一次請求的結果決定下一次更新的間隔。 */
export function getSystemInfoRefetchInterval(hasError: boolean): number {
  return hasError ? SYSTEM_INFO_RETRY_INTERVAL_MS : SYSTEM_INFO_REFRESH_INTERVAL_MS;
}

/** 訂閱系統設定摘要與各模組的實作狀態。 */
export function useSystemInfo(): UseQueryResult<SystemInfo> {
  return useQuery({
    queryKey: SYSTEM_INFO_QUERY_KEY,
    queryFn: ({ signal }) => getSystemInfo(signal),
    refetchInterval: (query) => getSystemInfoRefetchInterval(query.state.status === "error"),
    staleTime: SYSTEM_INFO_REFRESH_INTERVAL_MS,
    retry: false,
  });
}
