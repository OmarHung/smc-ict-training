import { toApiError, type ApiError } from "@/services/apiError";

/** react-query 查詢狀態裡，畫面真正需要的部分。 */
export interface QuerySnapshot<T> {
  data: T | undefined;
  error: unknown;
  /** 最近一次成功取得資料的時間（epoch 毫秒）；從未成功過則為 0。 */
  dataUpdatedAt: number;
}

/** 一個區塊要呈現的三種狀態：載入中、錯誤、正常。 */
export type ResourceView<T> =
  | { kind: "loading" }
  | { kind: "error"; error: ApiError; lastSuccessAt: number | null }
  | { kind: "ready"; data: T; refreshError: ApiError | null };

/**
 * 重新整理失敗、但手上還有舊資料時該怎麼辦：
 * - `discard`：即時狀態（health）不可以把舊資料當成現況，直接顯示錯誤。
 * - `keep`：很少變動的設定（system info）繼續顯示舊資料，另外標示更新失敗。
 */
export type StaleDataPolicy = "discard" | "keep";

export function toResourceView<T>(
  snapshot: QuerySnapshot<T>,
  staleDataPolicy: StaleDataPolicy,
): ResourceView<T> {
  const { data, error, dataUpdatedAt } = snapshot;
  const hasError = error !== null && error !== undefined;

  if (!hasError) {
    return data === undefined ? { kind: "loading" } : { kind: "ready", data, refreshError: null };
  }
  if (data !== undefined && staleDataPolicy === "keep") {
    return { kind: "ready", data, refreshError: toApiError(error) };
  }
  return {
    kind: "error",
    error: toApiError(error),
    lastSuccessAt: dataUpdatedAt > 0 ? dataUpdatedAt : null,
  };
}
