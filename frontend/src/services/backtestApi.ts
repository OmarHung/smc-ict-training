import { z } from "zod";

import {
  backtestDetailSchema,
  backtestJobSchema,
  backtestOptionsSchema,
  backtestTradeDetailSchema,
  backtestTradeSchema,
  equityPointSchema,
  groupMetricSchema,
  tradesMetaSchema,
  type BacktestDetail,
  type BacktestJob,
  type BacktestOptions,
  type BacktestRequest,
  type BacktestTradeDetail,
  type EquityPoint,
  type GroupMetric,
  type TradePage,
  type TradeQuery,
} from "@/types/backtest";

import { apiRequest, apiRequestWithMeta } from "./apiClient";

const BACKTESTS_PATH = "/api/v1/backtests";

const jobListSchema = z.array(backtestJobSchema);
const tradeListSchema = z.array(backtestTradeSchema);
const equityCurveSchema = z.array(equityPointSchema);
const groupMetricListSchema = z.array(groupMetricSchema);

function backtestPath(jobId: string): string {
  return `${BACKTESTS_PATH}/${encodeURIComponent(jobId)}`;
}

/** 只帶策略代號的查詢字串。 */
function variantQuery(variant: string): string {
  return new URLSearchParams({ variant }).toString();
}

/** 可以選的 Setup 定義、撮合時間框架、進場方式，以及各段設定的預設值與上限。 */
export function getBacktestOptions(signal?: AbortSignal): Promise<BacktestOptions> {
  return apiRequest(`${BACKTESTS_PATH}/options`, backtestOptionsSchema, { signal });
}

/** 建立回測（背景執行），回傳建立的工作。管理金鑰由 proxy 在伺服器端附上。 */
export function requestBacktest(request: BacktestRequest): Promise<BacktestJob> {
  return apiRequest(BACKTESTS_PATH, backtestJobSchema, { method: "POST", body: request });
}

/**
 * 重新執行沒有完成的回測：失敗的會回到等待中，等待中 / 執行中的只是重新派送。
 * 已經完成的不能重新執行（409 BACKTEST_ALREADY_SUCCEEDED）。管理金鑰由 proxy 在伺服器端附上。
 */
export function retryBacktest(jobId: string): Promise<BacktestJob> {
  return apiRequest(`${backtestPath(jobId)}/retry`, backtestJobSchema, { method: "POST" });
}

/** 回測清單，新的在前（後端預設回傳最近 50 個）；每個回測附上各策略的摘要。 */
export function getBacktests(signal?: AbortSignal): Promise<BacktestJob[]> {
  return apiRequest(BACKTESTS_PATH, jobListSchema, { signal });
}

/** 單一回測：設定、資料來源、資料上的提醒，以及每個策略完整的績效報告與基準比較。 */
export function getBacktest(jobId: string, signal?: AbortSignal): Promise<BacktestDetail> {
  return apiRequest(backtestPath(jobId), backtestDetailSchema, { signal });
}

/** 組出交易查詢的路徑；沒有指定的條件不會出現在網址上。 */
export function buildTradesPath(jobId: string, query: TradeQuery): string {
  const params = new URLSearchParams({
    variant: query.variant,
    limit: String(query.limit),
    offset: String(query.offset),
  });
  const filters: readonly (readonly [string, string | undefined])[] = [
    ["symbol", query.symbol],
    ["direction", query.direction],
    ["definition", query.definition],
    ["exit_reason", query.exitReason],
    ["outcome", query.outcome],
  ];
  for (const [name, value] of filters) {
    if (value !== undefined) {
      params.set(name, value);
    }
  }
  return `${backtestPath(jobId)}/trades?${params.toString()}`;
}

/** 一頁交易（依出場先後），`meta.total` 是符合條件的總筆數。回測還沒有完成時後端回 409。 */
export function getBacktestTrades(
  jobId: string,
  query: TradeQuery,
  signal?: AbortSignal,
): Promise<TradePage> {
  return apiRequestWithMeta(buildTradesPath(jobId, query), tradeListSchema, tradesMetaSchema, {
    signal,
  });
}

/** 一筆交易的明細：每一次成交、成本，以及進場當下的 Setup。 */
export function getBacktestTrade(
  jobId: string,
  variant: string,
  sequence: number,
  signal?: AbortSignal,
): Promise<BacktestTradeDetail> {
  const path = `${backtestPath(jobId)}/trades/${sequence}?${variantQuery(variant)}`;
  return apiRequest(path, backtestTradeDetailSchema, { signal });
}

/** 一個策略的權益曲線（最多約 2,000 個點，由舊到新）。 */
export function getBacktestEquity(
  jobId: string,
  variant: string,
  signal?: AbortSignal,
): Promise<EquityPoint[]> {
  return apiRequest(`${backtestPath(jobId)}/equity?${variantQuery(variant)}`, equityCurveSchema, {
    signal,
  });
}

/** 一個策略所有維度的分組績效（整體、方向、標的、Setup 定義、時段、趨勢、波動、月份、出場原因）。 */
export function getBacktestGroupMetrics(
  jobId: string,
  variant: string,
  signal?: AbortSignal,
): Promise<GroupMetric[]> {
  return apiRequest(
    `${backtestPath(jobId)}/metrics?${variantQuery(variant)}`,
    groupMetricListSchema,
    { signal },
  );
}
