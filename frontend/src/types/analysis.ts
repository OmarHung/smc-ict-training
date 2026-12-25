import { z } from "zod";

import type { Timeframe } from "./market";

/**
 * `/api/v1/analysis/*` 的資料契約。
 * 欄位以後端實際的回應為準（backend/app/schemas/analysis.py）；schema 是唯一來源，型別由它推導。
 *
 * 每筆結果都有兩個時間：
 * - `candle_time`：型態發生在哪一根 K 線（開盤時間）。
 * - `confirmed_at`：這筆結果最早可以被知道的時刻（確認它的那根 K 線的收盤時間）。
 */

/** 會被換算成圖表座標的時間，在邊界就擋掉無法解析的值。 */
export const timestampSchema = z.string().refine((value) => !Number.isNaN(Date.parse(value)), {
  message: "不是合法的時間",
});

/** 背景工作共用的狀態（backend/app/core/jobs.py）。決定輪詢與狀態標籤，所以不接受不認得的值。 */
export const analysisRunStatusSchema = z.enum(["pending", "running", "succeeded", "failed"]);

// 以下幾個代碼決定圖形怎麼畫（顏色、位置、形狀），不認得的值沒有辦法呈現，所以在邊界就拒絕。
export const directionSchema = z.enum(["bullish", "bearish"]);
export const swingKindSchema = z.enum(["high", "low"]);
export const breakKindSchema = z.enum(["bos", "choch", "mss"]);
export const zoneKindSchema = z.enum(["fvg", "inverse_fvg", "order_block", "breaker"]);
export const liquiditySideSchema = z.enum(["buy_side", "sell_side"]);
/** 時段的類別決定它畫在哪一個圖層、用哪一個顏色；時段的名稱則由分析的設定決定，不是固定的清單。 */
export const sessionCategorySchema = z.enum(["session", "killzone", "macro"]);

/**
 * 分析結束時的狀態摘要。方向、結構等代碼只用來顯示，
 * 後端之後增加新的值也不應該讓整份回應失效，所以保留成字串。
 */
export const timeframeSummarySchema = z.object({
  /** 摘要所描述的時刻：最後一根已處理 K 線的收盤時間。 */
  as_of: z.string().nullable(),
  bias: z.string().nullable(),
  internal_trend: z.string().nullable(),
  structure: z.string().nullable(),
  premium_discount: z.string().nullable(),
  /** 最後收盤價在 Dealing Range 中的位置（0 = 低點、1 = 高點，可能超出）。 */
  range_position: z.number().nullable(),
  in_ote: z.boolean().nullable(),
  liquidity_sweep: z.boolean(),
  sweep_type: z.string().nullable(),
  mss: z.string().nullable(),
  displacement: z.string().nullable(),
  fvg: z.boolean(),
  fvg_type: z.string().nullable(),
  active_sessions: z.array(z.string()),
});

export const analysisRunSchema = z.object({
  id: z.string(),
  exchange: z.string(),
  symbol: z.string(),
  timeframe: z.string(),
  status: analysisRunStatusSchema,
  range_start: z.string().nullable(),
  range_end: z.string().nullable(),
  rule_version: z.string(),
  config_fingerprint: z.string(),
  /** 分析完成時才寫入；尚未完成的分析是 0。 */
  bars_processed: z.number().int(),
  first_bar_time: z.string().nullable(),
  last_bar_time: z.string().nullable(),
  analysed_until: z.string().nullable(),
  missing_bars: z.number().int(),
  input_checksum: z.string().nullable(),
  /** 各類結果的筆數；key 之後可能增加，因此用 record 而不是固定欄位。 */
  result_counts: z.record(z.string(), z.number().int()).nullable(),
  summary: timeframeSummarySchema.nullable(),
  attempts: z.number().int(),
  error_message: z.string().nullable(),
  created_at: z.string(),
  started_at: z.string().nullable(),
  finished_at: z.string().nullable(),
});

/** `GET /analysis/runs/{id}`：多了這次分析實際使用的完整設定。 */
export const analysisRunDetailSchema = analysisRunSchema.extend({
  config: z.record(z.string(), z.unknown()),
});

export const swingSchema = z.object({
  kind: swingKindSchema,
  /** `internal` 或 `external`。 */
  scope: z.string(),
  price: z.number(),
  /** `HH`、`HL`、`LH`、`LL`、`EQH`、`EQL`；每個層級的第一個 Swing 沒有標籤。 */
  label: z.string().nullable(),
  candle_time: timestampSchema,
  confirmed_at: timestampSchema,
});

export const structureBreakSchema = z.object({
  kind: breakKindSchema,
  scope: z.string(),
  direction: directionSchema,
  /** 被突破的價位，以及它所屬的 Swing 是哪一根 K 線。 */
  level: z.number(),
  level_time: timestampSchema,
  candle_time: timestampSchema,
  confirmed_at: timestampSchema,
  trend_before: z.string().nullable(),
  with_displacement: z.boolean(),
  after_sweep: z.boolean(),
});

export const displacementSchema = z.object({
  direction: directionSchema,
  candle_time: timestampSchema,
  confirmed_at: timestampSchema,
  body_atr: z.number(),
  body_ratio: z.number(),
  volume_ratio: z.number().nullable(),
  consecutive: z.number().int(),
  relative_body: z.number().nullable(),
});

export const structureSchema = z.object({
  swings: z.array(swingSchema),
  breaks: z.array(structureBreakSchema),
  displacements: z.array(displacementSchema),
});

/** 價格區域：FVG、Inverse FVG、Order Block、Breaker 共用。 */
export const zoneSchema = z.object({
  id: z.number().int(),
  kind: zoneKindSchema,
  direction: directionSchema,
  top: z.number(),
  bottom: z.number(),
  midpoint: z.number(),
  invalidation_price: z.number(),
  candle_time: timestampSchema,
  confirmed_at: timestampSchema,
  /** `active`、`mitigated`、`invalidated`、`expired`。 */
  status: z.string(),
  fill_ratio: z.number().nullable(),
  mitigated_at: timestampSchema.nullable(),
  filled_at: timestampSchema.nullable(),
  invalidated_at: timestampSchema.nullable(),
  expired_at: timestampSchema.nullable(),
  /** 反轉而來的區域（Inverse FVG、Breaker）指向原本的區域。 */
  origin_zone_id: z.number().int().nullable(),
  with_displacement: z.boolean().nullable(),
  scope: z.string().nullish(),
  break_kind: z.string().nullish(),
  with_fvg: z.boolean().nullish(),
});

export const liquidityLevelSchema = z.object({
  id: z.number().int(),
  side: liquiditySideSchema,
  /** `swing`、`equal`、`previous_day`、`previous_week`、`previous_month`、`session`。 */
  kind: z.string(),
  price: z.number(),
  upper: z.number(),
  lower: z.number(),
  label: z.string(),
  touches: z.number().int(),
  scope: z.string().nullable(),
  candle_time: timestampSchema,
  confirmed_at: timestampSchema,
  /** `intact`、`raided`、`swept`。 */
  status: z.string(),
  raided_at: timestampSchema.nullable(),
  swept_at: timestampSchema.nullable(),
});

export const liquidityEventSchema = z.object({
  level_id: z.number().int(),
  /** `raid` 或 `sweep`。 */
  event_type: z.string(),
  side: liquiditySideSchema,
  kind: z.string(),
  price: z.number(),
  label: z.string(),
  confirmed_at: timestampSchema,
});

export const liquiditySchema = z.object({
  levels: z.array(liquidityLevelSchema),
  events: z.array(liquidityEventSchema),
});

/**
 * Dealing Range：每次區間改變時的一筆紀錄。
 * 某個時刻生效的區間，是 `confirmed_at` 不晚於那個時刻的最後一筆。
 */
export const dealingRangeSchema = z.object({
  low: z.number(),
  low_time: timestampSchema,
  high: z.number(),
  high_time: timestampSchema,
  direction: directionSchema,
  /** 區間的中點：以上是 Premium，以下是 Discount。 */
  equilibrium: z.number(),
  ote_low: z.number(),
  ote_high: z.number(),
  confirmed_at: timestampSchema,
});

/**
 * 已經結束的時段（交易時段、Kill Zone 或 Macro 時間窗）與它期間的高低點。
 * 進行中的時段要等結束後才知道完整的高低點，所以不會出現在結果裡。
 */
export const tradingSessionSchema = z.object({
  name: z.string(),
  category: sessionCategorySchema,
  /** 時段的起點（含）。 */
  start_time: timestampSchema,
  /** 時段的終點（不含）：最後一根是開盤時間早於它的那一根。 */
  end_time: timestampSchema,
  high: z.number(),
  low: z.number(),
  /** 時段結束的時刻。 */
  confirmed_at: timestampSchema,
});

/** 開盤價（例如 Daily Open、Midnight Open）：正好在那個時刻開盤的 K 線的開盤價。 */
export const openingPriceSchema = z.object({
  name: z.string(),
  candle_time: timestampSchema,
  price: z.number(),
  confirmed_at: timestampSchema,
});

export const sessionsSchema = z.object({
  sessions: z.array(tradingSessionSchema),
  opens: z.array(openingPriceSchema),
});

/** 結果查詢的 `meta`：這些結果是哪一次分析算出來的。 */
export const resultMetaSchema = z.object({
  run_id: z.string(),
  exchange: z.string(),
  symbol: z.string(),
  timeframe: z.string(),
  rule_version: z.string(),
  config_fingerprint: z.string(),
  analysed_until: z.string().nullable(),
  as_of: z.string().nullable(),
  /**
   * 符合條件的結果超過 `limit`：回傳的只是最新的 `limit` 筆。
   * 含多類結果的端點（structure、liquidity）只要有一類被截斷就是 true。
   */
  truncated: z.boolean(),
});

export const snapshotTimeframeSchema = timeframeSummarySchema.extend({
  run_id: z.string(),
});

/** 多時間框架的標準化輸出：每個時間框架取最新一次完成的分析，各自有自己的 `as_of`。 */
export const snapshotSchema = z.object({
  symbol: z.string(),
  /** 各時間框架的 `as_of` 中最晚的一個。 */
  timestamp: z.string().nullable(),
  market_bias: z.string().nullable(),
  timeframes: z.record(z.string(), snapshotTimeframeSchema),
});

export type AnalysisRunStatus = z.infer<typeof analysisRunStatusSchema>;
export type Direction = z.infer<typeof directionSchema>;
export type SwingKind = z.infer<typeof swingKindSchema>;
export type BreakKind = z.infer<typeof breakKindSchema>;
export type ZoneKind = z.infer<typeof zoneKindSchema>;
export type LiquiditySide = z.infer<typeof liquiditySideSchema>;
export type SessionCategory = z.infer<typeof sessionCategorySchema>;
export type TimeframeSummary = z.infer<typeof timeframeSummarySchema>;
export type AnalysisRun = z.infer<typeof analysisRunSchema>;
export type AnalysisRunDetail = z.infer<typeof analysisRunDetailSchema>;
export type Swing = z.infer<typeof swingSchema>;
export type StructureBreak = z.infer<typeof structureBreakSchema>;
export type Displacement = z.infer<typeof displacementSchema>;
export type Structure = z.infer<typeof structureSchema>;
export type Zone = z.infer<typeof zoneSchema>;
export type LiquidityLevel = z.infer<typeof liquidityLevelSchema>;
export type LiquidityEvent = z.infer<typeof liquidityEventSchema>;
export type Liquidity = z.infer<typeof liquiditySchema>;
export type DealingRange = z.infer<typeof dealingRangeSchema>;
export type TradingSession = z.infer<typeof tradingSessionSchema>;
export type OpeningPrice = z.infer<typeof openingPriceSchema>;
export type Sessions = z.infer<typeof sessionsSchema>;
export type ResultMeta = z.infer<typeof resultMetaSchema>;
export type SnapshotTimeframe = z.infer<typeof snapshotTimeframeSchema>;
export type Snapshot = z.infer<typeof snapshotSchema>;

/** 一次結果查詢的內容，連同它所依據的那一次分析。 */
export interface AnalysisResult<Data> {
  data: Data;
  meta: ResultMeta;
}

/** `POST /api/v1/analysis/run` 的 body。`start` / `end` 是帶時區的 ISO 8601 時間。 */
export interface AnalysisRequest {
  exchange?: string;
  symbol: string;
  timeframes: Timeframe[];
  /** 只分析開盤時間 >= start 的 K 線；省略表示從最早的資料開始。 */
  start?: string;
  /** 只分析開盤時間 < end 的 K 線；省略表示到最新的已收盤 K 線。 */
  end?: string;
  /** 規則設定：只列出想改的參數，其餘使用預設值。 */
  config?: Record<string, unknown>;
}

/** 結果查詢（structure、liquidity、order-blocks、fvg、premium-discount、sessions）共用的條件。 */
export interface ResultQuery {
  exchange: string;
  symbol: string;
  timeframe: Timeframe;
  /** 指定某一次分析；省略時後端使用最新完成的一次。 */
  runId?: string;
  /** 視窗起點（含）。 */
  start?: string;
  /** 視窗終點（不含）。 */
  end?: string;
  /** 每一類結果最多回傳幾筆（後端上限 5000）；超過時回傳最新的 `limit` 筆。 */
  limit: number;
}

/** `GET /api/v1/analysis/snapshot` 的對象。 */
export interface SnapshotTarget {
  exchange: string;
  symbol: string;
}
