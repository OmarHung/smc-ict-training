import { z } from "zod";

import {
  analysisRunDetailSchema,
  analysisRunSchema,
  dealingRangeSchema,
  liquiditySchema,
  resultMetaSchema,
  sessionsSchema,
  snapshotSchema,
  structureSchema,
  zoneSchema,
  type AnalysisRequest,
  type AnalysisResult,
  type AnalysisRun,
  type AnalysisRunDetail,
  type DealingRange,
  type Liquidity,
  type ResultQuery,
  type Sessions,
  type Snapshot,
  type SnapshotTarget,
  type Structure,
  type Zone,
} from "@/types/analysis";

import { apiRequest, apiRequestWithMeta } from "./apiClient";

const ANALYSIS_PATH = "/api/v1/analysis";

const runListSchema = z.array(analysisRunSchema);
const zoneListSchema = z.array(zoneSchema);
const dealingRangeListSchema = z.array(dealingRangeSchema);

/** 分析結果的端點；每一個都接受相同的查詢條件，並在 `meta` 說明結果來自哪一次分析。 */
export type ResultEndpoint =
  | "structure"
  | "liquidity"
  | "order-blocks"
  | "fvg"
  | "premium-discount"
  | "sessions";

/** 建立分析（背景執行），回傳建立的分析。管理金鑰由 proxy 在伺服器端附上。 */
export function requestAnalysis(request: AnalysisRequest): Promise<AnalysisRun[]> {
  return apiRequest(`${ANALYSIS_PATH}/run`, runListSchema, { method: "POST", body: request });
}

/** 分析紀錄，新的在前。 */
export function getAnalysisRuns(signal?: AbortSignal): Promise<AnalysisRun[]> {
  return apiRequest(`${ANALYSIS_PATH}/runs`, runListSchema, { signal });
}

/** 單一分析的狀態、資料範圍、摘要與完整設定。 */
export function getAnalysisRun(runId: string, signal?: AbortSignal): Promise<AnalysisRunDetail> {
  const path = `${ANALYSIS_PATH}/runs/${encodeURIComponent(runId)}`;
  return apiRequest(path, analysisRunDetailSchema, { signal });
}

/**
 * 重新執行沒有完成的分析：失敗的會回到等待中，等待中 / 執行中的只是重新派送。
 * 已經完成的分析不能重新執行（409 RUN_ALREADY_SUCCEEDED）。管理金鑰由 proxy 在伺服器端附上。
 */
export function retryAnalysisRun(runId: string): Promise<AnalysisRun> {
  const path = `${ANALYSIS_PATH}/runs/${encodeURIComponent(runId)}/retry`;
  return apiRequest(path, analysisRunSchema, { method: "POST" });
}

export function buildSnapshotPath(target: SnapshotTarget): string {
  const params = new URLSearchParams({ symbol: target.symbol, exchange: target.exchange });
  return `${ANALYSIS_PATH}/snapshot?${params.toString()}`;
}

/** 多時間框架的標準化輸出：每個時間框架取最新一次完成的分析。 */
export function getSnapshot(target: SnapshotTarget, signal?: AbortSignal): Promise<Snapshot> {
  return apiRequest(buildSnapshotPath(target), snapshotSchema, { signal });
}

/** 組出結果查詢的路徑；沒有指定的條件不會出現在網址上。 */
export function buildResultPath(endpoint: ResultEndpoint, query: ResultQuery): string {
  const params = new URLSearchParams({
    exchange: query.exchange,
    symbol: query.symbol,
    timeframe: query.timeframe,
    limit: String(query.limit),
  });
  if (query.runId !== undefined) {
    params.set("run_id", query.runId);
  }
  if (query.start !== undefined) {
    params.set("start", query.start);
  }
  if (query.end !== undefined) {
    params.set("end", query.end);
  }
  return `${ANALYSIS_PATH}/${endpoint}?${params.toString()}`;
}

function getResult<Data>(
  endpoint: ResultEndpoint,
  dataSchema: z.ZodType<Data>,
  query: ResultQuery,
  signal?: AbortSignal,
): Promise<AnalysisResult<Data>> {
  return apiRequestWithMeta(buildResultPath(endpoint, query), dataSchema, resultMetaSchema, {
    signal,
  });
}

/** 市場結構：Swing、BOS / CHoCH / MSS、Displacement（`confirmed_at` 落在視窗內的）。 */
export function getStructure(
  query: ResultQuery,
  signal?: AbortSignal,
): Promise<AnalysisResult<Structure>> {
  return getResult("structure", structureSchema, query, signal);
}

/** 流動性價位（視窗期間存在過的）與 Raid / Sweep 事件。 */
export function getLiquidity(
  query: ResultQuery,
  signal?: AbortSignal,
): Promise<AnalysisResult<Liquidity>> {
  return getResult("liquidity", liquiditySchema, query, signal);
}

/** Order Block 與 Breaker（視窗期間存在過的）。 */
export function getOrderBlocks(
  query: ResultQuery,
  signal?: AbortSignal,
): Promise<AnalysisResult<Zone[]>> {
  return getResult("order-blocks", zoneListSchema, query, signal);
}

/** FVG 與 Inverse FVG（視窗期間存在過的）。 */
export function getFairValueGaps(
  query: ResultQuery,
  signal?: AbortSignal,
): Promise<AnalysisResult<Zone[]>> {
  return getResult("fvg", zoneListSchema, query, signal);
}

/** Dealing Range 的變動紀錄（`confirmed_at` 落在視窗內的），由舊到新。 */
export function getDealingRanges(
  query: ResultQuery,
  signal?: AbortSignal,
): Promise<AnalysisResult<DealingRange[]>> {
  return getResult("premium-discount", dealingRangeListSchema, query, signal);
}

/** 已經結束的交易時段、Kill Zone、Macro 時間窗，以及開盤價（`confirmed_at` 落在視窗內的）。 */
export function getSessions(
  query: ResultQuery,
  signal?: AbortSignal,
): Promise<AnalysisResult<Sessions>> {
  return getResult("sessions", sessionsSchema, query, signal);
}
