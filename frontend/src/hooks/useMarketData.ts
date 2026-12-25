import { useQuery, type UseQueryResult } from "@tanstack/react-query";

import {
  getCapabilities,
  getCoverage,
  getMarketSymbols,
  getQualityReports,
} from "@/services/marketApi";
import type { Capability, Coverage, MarketSymbol, QualityReport } from "@/types/market";

/** 市場資料各個查詢的 key，重新整理與失效時共用。 */
export const MARKET_QUERY_KEYS = {
  symbols: ["market", "symbols"],
  coverage: ["market", "coverage"],
  qualityReports: ["market", "quality-reports"],
  capabilities: ["market", "capabilities"],
  syncJobs: ["market", "sync-jobs"],
} as const;

/** 這些清單只在同步工作完成時才會改變，平常每分鐘更新一次即可。 */
export const MARKET_REFRESH_INTERVAL_MS = 60_000;

/** 取得失敗時改用較短的間隔，後端恢復後畫面會自己跟上。 */
export const MARKET_RETRY_INTERVAL_MS = 10_000;

/** 依照上一次請求的結果決定下一次更新的間隔。 */
export function getMarketRefetchInterval(hasError: boolean): number {
  return hasError ? MARKET_RETRY_INTERVAL_MS : MARKET_REFRESH_INTERVAL_MS;
}

type MarketListFetcher<T> = (signal?: AbortSignal) => Promise<T[]>;

/** 四個清單的更新方式相同：不自動重試，失敗時縮短輪詢間隔。 */
function useMarketList<T>(
  queryKey: readonly string[],
  fetchList: MarketListFetcher<T>,
): UseQueryResult<T[]> {
  return useQuery({
    queryKey,
    queryFn: ({ signal }) => fetchList(signal),
    refetchInterval: (query) => getMarketRefetchInterval(query.state.status === "error"),
    staleTime: MARKET_REFRESH_INTERVAL_MS,
    retry: false,
  });
}

/** 交易標的與合約規格。 */
export function useMarketSymbols(): UseQueryResult<MarketSymbol[]> {
  return useMarketList(MARKET_QUERY_KEYS.symbols, getMarketSymbols);
}

/** 每個「標的 × 時間框架」已收集的 K 線範圍。 */
export function useCoverage(): UseQueryResult<Coverage[]> {
  return useMarketList(MARKET_QUERY_KEYS.coverage, getCoverage);
}

/** 資料品質報告。 */
export function useQualityReports(): UseQueryResult<QualityReport[]> {
  return useMarketList(MARKET_QUERY_KEYS.qualityReports, getQualityReports);
}

/** 交易所 adapter 支援的資料類型。 */
export function useCapabilities(): UseQueryResult<Capability[]> {
  return useMarketList(MARKET_QUERY_KEYS.capabilities, getCapabilities);
}
