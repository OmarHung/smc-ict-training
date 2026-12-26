import { keepPreviousData, useQuery, type UseQueryResult } from "@tanstack/react-query";

import { ApiError, isNotFoundError } from "@/services/apiError";
import {
  getBacktest,
  getBacktestEquity,
  getBacktestGroupMetrics,
  getBacktestOptions,
  getBacktests,
  getBacktestTrade,
  getBacktestTrades,
} from "@/services/backtestApi";
import type {
  BacktestDetail,
  BacktestJob,
  BacktestJobStatus,
  BacktestOptions,
  BacktestTradeDetail,
  EquityPoint,
  GroupMetric,
  TradePage,
  TradeQuery,
} from "@/types/backtest";

/** 回測功能各個查詢的 key，重新整理與失效時共用。 */
export const BACKTEST_QUERY_KEYS = {
  /** 回測頁面讀的所有查詢；「重新整理」用它一次全部重新取得。 */
  all: ["backtests"],
  options: ["backtests", "options"],
  jobs: ["backtests", "jobs"],
  /** 所有回測的明細（不論是哪一個）。 */
  details: ["backtests", "detail"],
  detail: (jobId: string) => ["backtests", "detail", jobId],
  /** 一個回測的結果（交易、權益曲線、分組績效）：回測完成之後才有。 */
  results: (jobId: string) => ["backtests", "results", jobId],
  trades: (jobId: string, query: TradeQuery) => ["backtests", "results", jobId, "trades", query],
  trade: (jobId: string, variant: string, sequence: number) => [
    "backtests",
    "results",
    jobId,
    "trade",
    variant,
    sequence,
  ],
  equity: (jobId: string, variant: string) => ["backtests", "results", jobId, "equity", variant],
  groupMetrics: (jobId: string, variant: string) => [
    "backtests",
    "results",
    jobId,
    "metrics",
    variant,
  ],
} as const;

/** 有回測還在進行時的輪詢間隔。 */
export const BACKTEST_ACTIVE_POLL_INTERVAL_MS = 2_000;

/** 全部結束後每分鐘更新一次，只用來發現其他來源（CLI、其他分頁）建立的回測。 */
export const BACKTEST_REFRESH_INTERVAL_MS = 60_000;

/** 取得失敗時改用較短的間隔，後端恢復後畫面會自己跟上。 */
export const BACKTEST_RETRY_INTERVAL_MS = 10_000;

/** 可以選的內容取決於後端的版本，執行期間不會改變；一小時內不重複查詢。 */
const OPTIONS_STALE_TIME_MS = 3_600_000;

const ACTIVE_STATUSES: ReadonlySet<BacktestJobStatus> = new Set(["pending", "running"]);

type JobStatus = Pick<BacktestJob, "status">;

/** 這個回測是否還在等待或執行。 */
export function isBacktestActive(job: JobStatus | undefined): boolean {
  return job !== undefined && ACTIVE_STATUSES.has(job.status);
}

/** 清單裡是否還有等待中或執行中的回測。 */
export function hasActiveBacktests(jobs: readonly JobStatus[] | undefined): boolean {
  return jobs?.some(isBacktestActive) ?? false;
}

/** 下一次更新的間隔：有回測在進行就每 2 秒輪詢，否則每分鐘一次；失敗時用重試的間隔。 */
export function getBacktestRefetchInterval(isActive: boolean, hasError: boolean): number {
  if (hasError) {
    return BACKTEST_RETRY_INTERVAL_MS;
  }
  return isActive ? BACKTEST_ACTIVE_POLL_INTERVAL_MS : BACKTEST_REFRESH_INTERVAL_MS;
}

/**
 * 單一回測明細下一次更新的間隔。找不到這個回測（404，例如打錯的網址）時不再重試：
 * 再問幾次答案都一樣；其他的錯誤（後端連不上…）可能會好，照常重試。
 */
export function getBacktestDetailRefetchInterval(isActive: boolean, error: unknown): number | false {
  if (error instanceof ApiError && isNotFoundError(error)) {
    return false;
  }
  return getBacktestRefetchInterval(isActive, error !== null && error !== undefined);
}

/** 建立回測時可以選的內容、各段設定的預設值與上限。 */
export function useBacktestOptions(): UseQueryResult<BacktestOptions> {
  return useQuery({
    queryKey: BACKTEST_QUERY_KEYS.options,
    queryFn: ({ signal }) => getBacktestOptions(signal),
    staleTime: OPTIONS_STALE_TIME_MS,
    retry: false,
  });
}

/** 訂閱回測清單。不做自動重試：輪詢本身就是重試。 */
export function useBacktests(): UseQueryResult<BacktestJob[]> {
  return useQuery({
    queryKey: BACKTEST_QUERY_KEYS.jobs,
    queryFn: ({ signal }) => getBacktests(signal),
    refetchInterval: (query) =>
      getBacktestRefetchInterval(
        hasActiveBacktests(query.state.data),
        query.state.status === "error",
      ),
    retry: false,
  });
}

/**
 * 單一回測的明細。還在等待或執行時每 2 秒輪詢，完成（或失敗）之後每分鐘一次；
 * 完成的回測內容不會再變，一分鐘一次只用來發現別處重新執行了失敗的回測。
 */
export function useBacktest(jobId: string): UseQueryResult<BacktestDetail> {
  return useQuery({
    queryKey: BACKTEST_QUERY_KEYS.detail(jobId),
    queryFn: ({ signal }) => getBacktest(jobId, signal),
    refetchInterval: (query) =>
      getBacktestDetailRefetchInterval(
        isBacktestActive(query.state.data),
        query.state.status === "error" ? query.state.error : null,
      ),
    retry: false,
  });
}

/**
 * 一個策略的一頁交易。換頁或換篩選條件時，新的一頁回來之前繼續顯示上一頁
 * （`isPlaceholderData` 為 true），表格與分頁不會閃成空白。完成的回測結果不會再變，所以不重新取得。
 */
export function useBacktestTrades(jobId: string, query: TradeQuery): UseQueryResult<TradePage> {
  return useQuery({
    queryKey: BACKTEST_QUERY_KEYS.trades(jobId, query),
    queryFn: ({ signal }) => getBacktestTrades(jobId, query, signal),
    placeholderData: keepPreviousData,
    staleTime: Number.POSITIVE_INFINITY,
    retry: false,
  });
}

/** 一筆交易的明細（成交、成本、進場當下的 Setup）。 */
export function useBacktestTrade(
  jobId: string,
  variant: string,
  sequence: number,
): UseQueryResult<BacktestTradeDetail> {
  return useQuery({
    queryKey: BACKTEST_QUERY_KEYS.trade(jobId, variant, sequence),
    queryFn: ({ signal }) => getBacktestTrade(jobId, variant, sequence, signal),
    staleTime: Number.POSITIVE_INFINITY,
    retry: false,
  });
}

/** 一個策略的權益曲線。 */
export function useBacktestEquity(jobId: string, variant: string): UseQueryResult<EquityPoint[]> {
  return useQuery({
    queryKey: BACKTEST_QUERY_KEYS.equity(jobId, variant),
    queryFn: ({ signal }) => getBacktestEquity(jobId, variant, signal),
    staleTime: Number.POSITIVE_INFINITY,
    retry: false,
  });
}

/** 一個策略所有維度的分組績效。 */
export function useBacktestGroupMetrics(
  jobId: string,
  variant: string,
): UseQueryResult<GroupMetric[]> {
  return useQuery({
    queryKey: BACKTEST_QUERY_KEYS.groupMetrics(jobId, variant),
    queryFn: ({ signal }) => getBacktestGroupMetrics(jobId, variant, signal),
    staleTime: Number.POSITIVE_INFINITY,
    retry: false,
  });
}
