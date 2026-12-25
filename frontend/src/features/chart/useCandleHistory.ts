import { useCallback } from "react";
import {
  skipToken,
  useInfiniteQuery,
  useQueryClient,
  type InfiniteData,
} from "@tanstack/react-query";

import { toResourceView, type ResourceView } from "@/lib/resourceView";
import { getCandles } from "@/services/marketApi";
import type { Candle, Timeframe } from "@/types/market";

import { getEarlierCursor, mergeCandlePages, type CandleBar } from "./candleBars";

/** 每次載入的 K 線數量（後端的上限是 5000）。 */
export const CANDLE_PAGE_SIZE = 1000;

/** 要看的是哪一組 K 線。 */
export interface CandleSelection {
  exchange: string;
  symbol: string;
  timeframe: Timeframe;
  /** 是否包含尚未收盤的 K 線。預設不包含：後續的分析只使用已收盤的 K 線。 */
  includeUnclosed: boolean;
}

/** 一組 K 線的載入狀態，以及往前載入更早資料的操作。 */
export interface CandleHistory {
  /**
   * 目前載入的 K 線，由舊到新。往前載入失敗時仍然是 `ready`，
   * 已經載入的部分照常顯示，失敗的原因放在 `refreshError`。
   */
  view: ResourceView<readonly CandleBar[]>;
  /** 後端是否還有更早的 K 線。 */
  hasEarlier: boolean;
  isLoadingEarlier: boolean;
  /** 圖表捲到最左邊時呼叫：有更早的資料、沒有正在載入、上一次也沒有失敗時才會發出請求。 */
  loadEarlier: () => void;
  /** 上一次往前載入失敗之後，由使用者手動重試。 */
  retryLoadEarlier: () => void;
  /** 丟掉已經載入的內容，重新取得最新的一頁。 */
  reload: () => void;
}

type CandlePageParam = string | undefined;

export function candleQueryKey(selection: CandleSelection | null) {
  return ["market", "candles", selection] as const;
}

function selectBars(data: InfiniteData<Candle[], CandlePageParam>): CandleBar[] {
  return mergeCandlePages(data.pages);
}

/**
 * 載入一組 K 線，並支援往前載入更早的資料。
 *
 * 後端回傳的是區間內最新的 `limit` 根：第一頁不指定區間，拿到的就是最近的資料；
 * 之後每一頁用目前最舊那根的開盤時間當 `end`（不含）往前取，直到回傳的不到一整頁。
 * 不自動重新整理：K 線圖顯示的是按下載入當下的資料，要更新由使用者按重新整理。
 *
 * @param selection 還不知道要看哪個標的時傳 null，不會發出請求。
 */
export function useCandleHistory(selection: CandleSelection | null): CandleHistory {
  const queryClient = useQueryClient();
  const queryKey = candleQueryKey(selection);
  const query = useInfiniteQuery({
    queryKey,
    queryFn:
      selection === null
        ? skipToken
        : ({ pageParam, signal }) =>
            getCandles({ ...selection, limit: CANDLE_PAGE_SIZE, end: pageParam }, signal),
    initialPageParam: undefined as CandlePageParam,
    getNextPageParam: (oldestPage) => getEarlierCursor(oldestPage, CANDLE_PAGE_SIZE),
    select: selectBars,
    staleTime: Number.POSITIVE_INFINITY,
    retry: false,
  });
  const { fetchNextPage, hasNextPage, isFetchingNextPage, isFetchNextPageError } = query;

  // cancelRefetch: false —— 已經有請求在路上時不重新發一次。
  const retryLoadEarlier = useCallback(() => {
    void fetchNextPage({ cancelRefetch: false });
  }, [fetchNextPage]);

  const canLoadEarlier = hasNextPage && !isFetchingNextPage && !isFetchNextPageError;
  const loadEarlier = useCallback(() => {
    if (canLoadEarlier) {
      retryLoadEarlier();
    }
  }, [canLoadEarlier, retryLoadEarlier]);

  const reload = useCallback(() => {
    void queryClient.resetQueries({ queryKey: candleQueryKey(selection), exact: true });
  }, [queryClient, selection]);

  return {
    view: toResourceView(query, "keep"),
    hasEarlier: hasNextPage,
    isLoadingEarlier: isFetchingNextPage,
    loadEarlier,
    retryLoadEarlier,
    reload,
  };
}
