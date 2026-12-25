import { z } from "zod";

/**
 * `/api/v1/market/*` 的資料契約。
 * 欄位以後端實際的回應為準（backend/app/schemas/market.py）；schema 是唯一來源，型別由它推導。
 */

/** 後端支援的時間框架代碼，由短到長。 */
export const TIMEFRAMES = ["1m", "5m", "15m", "1H", "4H", "1D"] as const;

/** `POST /market/sync` 可以要求同步的資料類型。 */
export const SYNC_DATA_TYPES = [
  "candles",
  "instrument",
  "funding_rate",
  "open_interest",
  "order_book",
] as const;

/** `POST /market/sync` 接受的模式；snapshot 與 import 只會由後端自己產生。 */
export const REQUESTABLE_SYNC_MODES = ["incremental", "backfill"] as const;

export const timeframeSchema = z.enum(TIMEFRAMES);
export const syncDataTypeSchema = z.enum(SYNC_DATA_TYPES);
export const requestableSyncModeSchema = z.enum(REQUESTABLE_SYNC_MODES);
export const syncJobStatusSchema = z.enum(["pending", "running", "succeeded", "failed"]);
export const qualityStatusSchema = z.enum(["pass", "warn", "fail"]);

/** K 線的時間會被換算成圖表的座標，所以在邊界就擋掉無法解析的值。 */
const candleTimeSchema = z.string().refine((value) => !Number.isNaN(Date.parse(value)), {
  message: "不是合法的時間",
});

/** 合約規格欄位在同步之前是 null，畫面要如實顯示「尚未同步」。 */
export const marketSymbolSchema = z.object({
  exchange: z.string(),
  symbol: z.string(),
  market_type: z.string(),
  base_asset: z.string().nullable(),
  quote_asset: z.string().nullable(),
  settle_asset: z.string().nullable(),
  contract_value: z.number().nullable(),
  contract_value_currency: z.string().nullable(),
  contract_multiplier: z.number().nullable(),
  tick_size: z.number().nullable(),
  lot_size: z.number().nullable(),
  min_order_size: z.number().nullable(),
  max_leverage: z.number().nullable(),
  listed_at: z.string().nullable(),
  spec_synced_at: z.string().nullable(),
  is_active: z.boolean(),
});

export const candleSchema = z.object({
  open_time: candleTimeSchema,
  close_time: candleTimeSchema,
  open: z.number(),
  high: z.number(),
  low: z.number(),
  close: z.number(),
  /** Base asset 的數量。 */
  volume: z.number(),
  quote_volume: z.number().nullable(),
  is_closed: z.boolean(),
});

export const syncJobSchema = z.object({
  id: z.string(),
  exchange: z.string(),
  symbol: z.string(),
  // data_type 與 mode 只用來顯示，後端之後增加新的值也不應該讓整份清單失效。
  data_type: z.string(),
  timeframe: z.string().nullable(),
  mode: z.string(),
  status: syncJobStatusSchema,
  range_start: z.string().nullable(),
  range_end: z.string().nullable(),
  progress_cursor: z.string().nullable(),
  rows_fetched: z.number().int(),
  rows_inserted: z.number().int(),
  rows_updated: z.number().int(),
  rows_rejected: z.number().int(),
  attempts: z.number().int(),
  error_message: z.string().nullable(),
  created_at: z.string(),
  started_at: z.string().nullable(),
  finished_at: z.string().nullable(),
});

export const coverageSchema = z.object({
  exchange: z.string(),
  symbol: z.string(),
  timeframe: z.string(),
  first_open_time: z.string(),
  last_open_time: z.string(),
  total_rows: z.number().int(),
  closed_rows: z.number().int(),
});

/** 一段連續缺漏的 K 線（由 backend/app/services/market_quality.py 寫入）。 */
export const qualityGapSchema = z.object({
  start: z.string(),
  end: z.string(),
  missing: z.number().int(),
});

/**
 * 品質檢查發現的問題：被拒絕的 K 線（例如 `out_of_range`）與早該收盤卻還沒確認的 K 線
 * （`stale_unclosed`）帶 `open_time`，無法解析的匯入列帶 `row`。
 * `code` 只用來顯示，後端之後增加新的代碼也不應該讓整份清單失效。
 */
export const qualityIssueSchema = z.object({
  code: z.string(),
  message: z.string(),
  open_time: z.string().nullish(),
  row: z.number().int().nullish(),
});

export const qualityReportSchema = z.object({
  id: z.number().int(),
  exchange: z.string(),
  symbol: z.string(),
  data_type: z.string(),
  timeframe: z.string().nullable(),
  sync_job_id: z.string().nullable(),
  range_start: z.string(),
  range_end: z.string(),
  checked_at: z.string(),
  status: qualityStatusSchema,
  total_rows: z.number().int(),
  expected_rows: z.number().int(),
  missing_count: z.number().int(),
  duplicate_count: z.number().int(),
  invalid_count: z.number().int(),
  unclosed_count: z.number().int(),
  gaps: z.array(qualityGapSchema),
  issues: z.array(qualityIssueSchema),
});

export const capabilitySchema = z.object({
  capability: z.string(),
  supported: z.boolean(),
  /** 限制，或不支援的原因。 */
  note: z.string(),
});

export type Timeframe = z.infer<typeof timeframeSchema>;
export type SyncDataType = z.infer<typeof syncDataTypeSchema>;
export type RequestableSyncMode = z.infer<typeof requestableSyncModeSchema>;
export type SyncJobStatus = z.infer<typeof syncJobStatusSchema>;
export type QualityStatus = z.infer<typeof qualityStatusSchema>;
export type MarketSymbol = z.infer<typeof marketSymbolSchema>;
export type Candle = z.infer<typeof candleSchema>;
export type SyncJob = z.infer<typeof syncJobSchema>;
export type Coverage = z.infer<typeof coverageSchema>;
export type QualityGap = z.infer<typeof qualityGapSchema>;
export type QualityIssue = z.infer<typeof qualityIssueSchema>;
export type QualityReport = z.infer<typeof qualityReportSchema>;
export type Capability = z.infer<typeof capabilitySchema>;

/** `POST /api/v1/market/sync` 的 body。`start` / `end` 是帶時區的 ISO 8601 時間。 */
export interface SyncRequest {
  exchange?: string;
  symbols: string[];
  timeframes: Timeframe[];
  data_types: SyncDataType[];
  mode: RequestableSyncMode;
  start?: string;
  end?: string;
}

/** `GET /api/v1/market/candles` 的查詢條件。 */
export interface CandleQuery {
  exchange: string;
  symbol: string;
  timeframe: Timeframe;
  /** 一次最多 5000 根；區間內超過這個數量時，後端回傳最新的 `limit` 根。 */
  limit: number;
  includeUnclosed: boolean;
  /** 開盤時間的上界（不含）；省略時取到最新的一根。 */
  end?: string;
}
