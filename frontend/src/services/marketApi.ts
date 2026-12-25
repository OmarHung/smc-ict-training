import { z } from "zod";

import {
  candleSchema,
  capabilitySchema,
  coverageSchema,
  marketSymbolSchema,
  qualityReportSchema,
  syncJobSchema,
  type Candle,
  type CandleQuery,
  type Capability,
  type Coverage,
  type MarketSymbol,
  type QualityReport,
  type SyncJob,
  type SyncRequest,
} from "@/types/market";

import { apiRequest } from "./apiClient";

const MARKET_PATH = "/api/v1/market";

const symbolListSchema = z.array(marketSymbolSchema);
const candleListSchema = z.array(candleSchema);
const syncJobListSchema = z.array(syncJobSchema);
const coverageListSchema = z.array(coverageSchema);
const qualityReportListSchema = z.array(qualityReportSchema);
const capabilityListSchema = z.array(capabilitySchema);

/** 交易標的與合約規格。 */
export function getMarketSymbols(signal?: AbortSignal): Promise<MarketSymbol[]> {
  return apiRequest(`${MARKET_PATH}/symbols`, symbolListSchema, { signal });
}

/** 每個「標的 × 時間框架」已收集的 K 線範圍與筆數。 */
export function getCoverage(signal?: AbortSignal): Promise<Coverage[]> {
  return apiRequest(`${MARKET_PATH}/coverage`, coverageListSchema, { signal });
}

/** 資料品質報告，新的在前。 */
export function getQualityReports(signal?: AbortSignal): Promise<QualityReport[]> {
  return apiRequest(`${MARKET_PATH}/quality-reports`, qualityReportListSchema, { signal });
}

/** 同步工作清單，新的在前。 */
export function getSyncJobs(signal?: AbortSignal): Promise<SyncJob[]> {
  return apiRequest(`${MARKET_PATH}/sync-jobs`, syncJobListSchema, { signal });
}

/** 交易所 adapter 實際支援的資料類型。 */
export function getCapabilities(signal?: AbortSignal): Promise<Capability[]> {
  return apiRequest(`${MARKET_PATH}/capabilities`, capabilityListSchema, { signal });
}

/** 組出 K 線查詢的路徑；沒有指定的條件不會出現在網址上。 */
export function buildCandlesPath(query: CandleQuery): string {
  const params = new URLSearchParams({
    exchange: query.exchange,
    symbol: query.symbol,
    timeframe: query.timeframe,
    limit: String(query.limit),
  });
  if (query.end !== undefined) {
    params.set("end", query.end);
  }
  if (query.includeUnclosed) {
    params.set("include_unclosed", "true");
  }
  return `${MARKET_PATH}/candles?${params.toString()}`;
}

/** 查詢 K 線，由舊到新排序。預設只有已收盤的 K 線。 */
export function getCandles(query: CandleQuery, signal?: AbortSignal): Promise<Candle[]> {
  return apiRequest(buildCandlesPath(query), candleListSchema, { signal });
}

/** 建立同步工作（背景執行），回傳建立的工作。管理金鑰由 proxy 在伺服器端附上。 */
export function requestSync(request: SyncRequest): Promise<SyncJob[]> {
  return apiRequest(`${MARKET_PATH}/sync`, syncJobListSchema, { method: "POST", body: request });
}
