import type {
  AnalysisRun,
  AnalysisRunDetail,
  DealingRange,
  Liquidity,
  LiquidityLevel,
  ResultMeta,
  Sessions,
  Snapshot,
  SnapshotTimeframe,
  Structure,
  StructureBreak,
  Swing,
  TimeframeSummary,
  TradingSession,
  Zone,
} from "@/types/analysis";

import type { StubResponse } from "./stubBackend";

/**
 * 分析功能的測試專用資料，欄位與後端 `/api/v1/analysis/*` 的回應相同。
 * 只能被 *.test.ts(x) 匯入；畫面上的資料一律來自後端 API。
 */

export const ANALYSIS_PATHS = {
  run: "/api/v1/analysis/run",
  runs: "/api/v1/analysis/runs",
  snapshot: "/api/v1/analysis/snapshot?symbol=BTC-USDT-SWAP&exchange=okx",
} as const;

export function runDetailPath(runId: string): string {
  return `${ANALYSIS_PATHS.runs}/${runId}`;
}

export function retryPath(runId: string): string {
  return `${ANALYSIS_PATHS.runs}/${runId}/retry`;
}

export const HOURLY_SUMMARY: TimeframeSummary = {
  as_of: "2026-12-25T16:00:00Z",
  bias: "bullish",
  internal_trend: "bullish",
  structure: "HH_HL",
  premium_discount: "premium",
  range_position: 0.5044930417495042,
  in_ote: false,
  liquidity_sweep: true,
  sweep_type: "SSL",
  mss: null,
  displacement: null,
  fvg: true,
  fvg_type: "bearish",
  active_sessions: [],
};

export const SUCCEEDED_RUN: AnalysisRun = {
  id: "34b1cd0f-3909-4223-bbe2-a7cbe244be8c",
  exchange: "okx",
  symbol: "BTC-USDT-SWAP",
  timeframe: "1H",
  status: "succeeded",
  range_start: null,
  range_end: null,
  rule_version: "1.0.0",
  config_fingerprint: "bfbaba9f9b826d9e",
  bars_processed: 26152,
  first_bar_time: "2024-01-01T00:00:00Z",
  last_bar_time: "2026-12-25T15:00:00Z",
  analysed_until: "2026-12-25T16:00:00Z",
  missing_bars: 0,
  input_checksum: "a8067bedd29edf02e2d279f5a7f0d86887a5089f034b9004831d99395bc42f3b",
  result_counts: {
    order_blocks: 1586,
    swing_points: 10647,
    displacements: 1105,
    opening_prices: 2180,
    fair_value_gaps: 9472,
    liquidity_zones: 18190,
    liquidity_events: 27073,
    trading_sessions: 7629,
    market_structures: 3948,
    premium_discount_zones: 3296,
  },
  summary: HOURLY_SUMMARY,
  attempts: 1,
  error_message: null,
  created_at: "2026-12-25T17:50:06.391542Z",
  started_at: "2026-12-25T17:50:14.100000Z",
  finished_at: "2026-12-25T17:50:21.900000Z",
};

/** 剛建立、還沒開始的分析：根數與結果都還不存在。 */
export const PENDING_RUN: AnalysisRun = {
  ...SUCCEEDED_RUN,
  id: "11111111-aaaa-4aaa-8aaa-111111111111",
  timeframe: "4H",
  status: "pending",
  range_start: "2026-11-01T00:00:00Z",
  range_end: "2026-12-01T00:00:00Z",
  bars_processed: 0,
  first_bar_time: null,
  last_bar_time: null,
  analysed_until: null,
  input_checksum: null,
  result_counts: null,
  summary: null,
  attempts: 0,
  created_at: "2026-12-25T18:10:00Z",
  started_at: null,
  finished_at: null,
};

export const RUNNING_RUN: AnalysisRun = {
  ...PENDING_RUN,
  id: "22222222-bbbb-4bbb-8bbb-222222222222",
  timeframe: "15m",
  status: "running",
  range_start: null,
  range_end: null,
  attempts: 1,
  started_at: "2026-12-25T18:10:02Z",
};

export const FAILED_RUN: AnalysisRun = {
  ...PENDING_RUN,
  id: "33333333-cccc-4ccc-8ccc-333333333333",
  timeframe: "5m",
  status: "failed",
  range_start: null,
  range_end: null,
  attempts: 1,
  error_message: "無法派送到背景工作佇列",
  created_at: "2026-12-25T17:00:00Z",
};

/** 失敗的分析重新執行之後，後端回傳的內容：回到等待中，錯誤訊息清掉，嘗試次數加一。 */
export const RETRIED_RUN: AnalysisRun = {
  ...FAILED_RUN,
  status: "pending",
  attempts: 2,
  error_message: null,
};

/** 有缺漏 K 線的分析。 */
export const GAPPY_RUN: AnalysisRun = {
  ...SUCCEEDED_RUN,
  id: "44444444-dddd-4ddd-8ddd-444444444444",
  timeframe: "1D",
  bars_processed: 1089,
  missing_bars: 3,
  analysed_until: "2026-12-25T00:00:00Z",
  created_at: "2026-12-25T16:00:00Z",
};

export const ANALYSIS_RUNS: AnalysisRun[] = [SUCCEEDED_RUN, FAILED_RUN, GAPPY_RUN];

export const RUN_DETAIL: AnalysisRunDetail = {
  ...SUCCEEDED_RUN,
  config: {
    rule_version: "1.0.0",
    history_size: 500,
    swing: { internal_left: 2, internal_right: 2, external_left: 5, external_right: 5 },
    fvg: { mitigation: "touch", invalidation: "close", max_age_bars: null },
  },
};

export const RESULT_META: ResultMeta = {
  run_id: SUCCEEDED_RUN.id,
  exchange: "okx",
  symbol: "BTC-USDT-SWAP",
  timeframe: "1H",
  rule_version: "1.0.0",
  config_fingerprint: "bfbaba9f9b826d9e",
  analysed_until: "2026-12-25T16:00:00Z",
  as_of: "2026-12-25T16:00:00Z",
  truncated: false,
};

/** 符合條件的結果超過 `limit`，後端只回傳了最新的幾筆。 */
export const TRUNCATED_META: ResultMeta = { ...RESULT_META, truncated: true };

/** 13:00 那根的 Swing High，內部結構先確認。 */
export const INTERNAL_SWING_HIGH: Swing = {
  kind: "high",
  scope: "internal",
  price: 49040,
  label: "LH",
  candle_time: "2026-12-25T13:00:00Z",
  confirmed_at: "2026-12-25T15:00:00Z",
};

/** 同一個高點也是外部結構的 Swing（標籤是與前一個外部 Swing 比較的結果）。 */
export const EXTERNAL_SWING_HIGH: Swing = {
  ...INTERNAL_SWING_HIGH,
  scope: "external",
  label: "HH",
};

export const INTERNAL_SWING_LOW: Swing = {
  kind: "low",
  scope: "internal",
  price: 48980,
  label: "HL",
  candle_time: "2026-12-25T12:00:00Z",
  confirmed_at: "2026-12-25T14:00:00Z",
};

/** 14:00 那根向上突破 12:00 的高點。 */
export const BULLISH_BOS: StructureBreak = {
  kind: "bos",
  scope: "external",
  direction: "bullish",
  level: 49030,
  level_time: "2026-12-25T12:00:00Z",
  candle_time: "2026-12-25T14:00:00Z",
  confirmed_at: "2026-12-25T15:00:00Z",
  trend_before: "bullish",
  with_displacement: false,
  after_sweep: false,
};

export const BEARISH_CHOCH: StructureBreak = {
  ...BULLISH_BOS,
  kind: "choch",
  scope: "internal",
  direction: "bearish",
  level: 48990,
  level_time: "2026-12-25T12:00:00Z",
  candle_time: "2026-12-25T13:00:00Z",
  confirmed_at: "2026-12-25T14:00:00Z",
  with_displacement: true,
};

/** MSS 與它的 CHoCH 是同一次突破，後端各回報一筆。 */
export const BEARISH_MSS: StructureBreak = { ...BEARISH_CHOCH, kind: "mss" };

export const STRUCTURE: Structure = {
  swings: [INTERNAL_SWING_LOW, INTERNAL_SWING_HIGH, EXTERNAL_SWING_HIGH],
  breaks: [BEARISH_CHOCH, BEARISH_MSS, BULLISH_BOS],
  displacements: [
    {
      direction: "bearish",
      candle_time: "2026-12-25T13:00:00Z",
      confirmed_at: "2026-12-25T14:00:00Z",
      body_atr: 1.84,
      body_ratio: 0.8,
      volume_ratio: 2.27,
      consecutive: 2,
      relative_body: 5.33,
    },
  ],
};

/** 中間那根是 13:00、到分析結束都還有效的 FVG。 */
export const ACTIVE_FVG: Zone = {
  id: 11058,
  kind: "fvg",
  direction: "bearish",
  top: 49020,
  bottom: 49000,
  midpoint: 49010,
  invalidation_price: 49020,
  candle_time: "2026-12-25T13:00:00Z",
  confirmed_at: "2026-12-25T15:00:00Z",
  status: "active",
  fill_ratio: 0,
  mitigated_at: null,
  filled_at: null,
  invalidated_at: null,
  expired_at: null,
  origin_zone_id: null,
  with_displacement: false,
  scope: null,
  break_kind: null,
  with_fvg: null,
};

/** 在載入範圍之前形成、14:00 收盤時失效的 FVG。 */
export const INVALIDATED_FVG: Zone = {
  ...ACTIVE_FVG,
  id: 11056,
  direction: "bullish",
  top: 48990,
  bottom: 48970,
  midpoint: 48980,
  invalidation_price: 48970,
  candle_time: "2026-12-25T09:00:00Z",
  confirmed_at: "2026-12-25T11:00:00Z",
  status: "invalidated",
  fill_ratio: 1,
  mitigated_at: "2026-12-25T13:00:00Z",
  filled_at: "2026-12-25T14:00:00Z",
  invalidated_at: "2026-12-25T14:00:00Z",
};

/** 上面那個 FVG 失效之後反轉成的 Inverse FVG：`candle_time` 沿用原本的區域。 */
export const INVERSE_FVG: Zone = {
  ...INVALIDATED_FVG,
  id: 11057,
  kind: "inverse_fvg",
  direction: "bearish",
  invalidation_price: 48990,
  confirmed_at: "2026-12-25T14:00:00Z",
  status: "active",
  fill_ratio: 0,
  mitigated_at: null,
  filled_at: null,
  invalidated_at: null,
  origin_zone_id: 11056,
  with_displacement: null,
};

export const FAIR_VALUE_GAPS: Zone[] = [INVALIDATED_FVG, INVERSE_FVG, ACTIVE_FVG];

export const ORDER_BLOCK: Zone = {
  ...ACTIVE_FVG,
  id: 11042,
  kind: "order_block",
  direction: "bullish",
  top: 49010,
  bottom: 48985,
  midpoint: 48997.5,
  invalidation_price: 48985,
  candle_time: "2026-12-25T12:00:00Z",
  confirmed_at: "2026-12-25T15:00:00Z",
  status: "mitigated",
  mitigated_at: "2026-12-25T15:00:00Z",
  with_displacement: true,
  scope: "external",
  break_kind: "choch",
  with_fvg: false,
};

/** Order Block 失效後反轉成的 Breaker。 */
export const BREAKER: Zone = {
  ...ORDER_BLOCK,
  id: 11030,
  kind: "breaker",
  direction: "bearish",
  candle_time: "2026-12-20T13:00:00Z",
  confirmed_at: "2026-12-25T13:00:00Z",
  status: "active",
  mitigated_at: null,
  origin_zone_id: 10999,
  with_displacement: null,
  break_kind: null,
  with_fvg: null,
};

export const ORDER_BLOCKS: Zone[] = [BREAKER, ORDER_BLOCK];

/** 到分析結束都沒有被取走的買方流動性。 */
export const INTACT_LEVEL: LiquidityLevel = {
  id: 18189,
  side: "buy_side",
  kind: "swing",
  price: 49040,
  upper: 49040,
  lower: 49040,
  label: "HH",
  touches: 1,
  scope: "internal",
  candle_time: "2026-12-25T13:00:00Z",
  confirmed_at: "2026-12-25T15:00:00Z",
  status: "intact",
  raided_at: null,
  swept_at: null,
};

/** 前一日低點：在載入範圍之前形成，14:00 收盤時被取走。 */
export const SWEPT_LEVEL: LiquidityLevel = {
  ...INTACT_LEVEL,
  id: 18100,
  side: "sell_side",
  kind: "previous_day",
  price: 48975,
  upper: 48975,
  lower: 48975,
  label: "PDL",
  scope: null,
  candle_time: "2026-12-24T07:00:00Z",
  confirmed_at: "2026-12-25T00:00:00Z",
  status: "swept",
  raided_at: "2026-12-25T14:00:00Z",
  swept_at: "2026-12-25T14:00:00Z",
};

export const LIQUIDITY: Liquidity = {
  levels: [SWEPT_LEVEL, INTACT_LEVEL],
  events: [
    {
      level_id: SWEPT_LEVEL.id,
      event_type: "raid",
      side: "sell_side",
      kind: "previous_day",
      price: 48975,
      label: "PDL",
      confirmed_at: "2026-12-25T14:00:00Z",
    },
    {
      level_id: SWEPT_LEVEL.id,
      event_type: "sweep",
      side: "sell_side",
      kind: "previous_day",
      price: 48975,
      label: "PDL",
      confirmed_at: "2026-12-25T14:00:00Z",
    },
  ],
};

/** 分析結束時生效的 Dealing Range：13:00 的高點與 12:00 的低點。 */
export const LATEST_DEALING_RANGE: DealingRange = {
  low: 48980,
  low_time: "2026-12-25T12:00:00Z",
  high: 49040,
  high_time: "2026-12-25T13:00:00Z",
  direction: "bullish",
  equilibrium: 49010,
  ote_low: 48992.6,
  ote_high: 49002.92,
  confirmed_at: "2026-12-25T15:00:00Z",
};

/** 在它之前生效的區間，已經被上面那一筆取代。 */
export const EARLIER_DEALING_RANGE: DealingRange = {
  ...LATEST_DEALING_RANGE,
  high: 49030,
  high_time: "2026-12-25T12:00:00Z",
  direction: "bearish",
  equilibrium: 49005,
  ote_low: 49010.9,
  ote_high: 49019.5,
  confirmed_at: "2026-12-25T14:00:00Z",
};

export const DEALING_RANGES: DealingRange[] = [EARLIER_DEALING_RANGE, LATEST_DEALING_RANGE];

/** 在載入的三根 K 線（12:00 起）之前就結束的時段。 */
export const LONDON_SESSION: TradingSession = {
  name: "london",
  category: "session",
  start_time: "2026-12-25T07:00:00Z",
  end_time: "2026-12-25T10:00:00Z",
  high: 49060,
  low: 48950,
  confirmed_at: "2026-12-25T10:00:00Z",
};

/** 11:00 開始、14:00 結束的時段：開頭的一小時在載入範圍之前。 */
export const NEW_YORK_SESSION: TradingSession = {
  name: "new_york",
  category: "session",
  start_time: "2026-12-25T11:00:00Z",
  end_time: "2026-12-25T14:00:00Z",
  high: 49040,
  low: 48980,
  confirmed_at: "2026-12-25T14:00:00Z",
};

/** Kill Zone 裡面一小時的 Macro 時間窗：只有 13:00 那一根。 */
export const SILVER_BULLET: TradingSession = {
  name: "silver_bullet_am",
  category: "macro",
  start_time: "2026-12-25T13:00:00Z",
  end_time: "2026-12-25T14:00:00Z",
  high: 49040,
  low: 49000,
  confirmed_at: "2026-12-25T14:00:00Z",
};

/** 剛好涵蓋載入的三根 K 線的 Kill Zone。 */
export const NEW_YORK_KILLZONE: TradingSession = {
  name: "new_york_killzone",
  category: "killzone",
  start_time: "2026-12-25T12:00:00Z",
  end_time: "2026-12-25T15:00:00Z",
  high: 49040,
  low: 48975,
  confirmed_at: "2026-12-25T15:00:00Z",
};

/** `GET /analysis/sessions` 的內容：已經結束的時段（由舊到新）與開盤價。 */
export const SESSIONS: Sessions = {
  sessions: [LONDON_SESSION, NEW_YORK_SESSION, SILVER_BULLET, NEW_YORK_KILLZONE],
  opens: [
    {
      name: "daily_open",
      candle_time: "2026-12-25T00:00:00Z",
      price: 49185.4,
      confirmed_at: "2026-12-25T01:00:00Z",
    },
  ],
};

const HOURLY_SNAPSHOT: SnapshotTimeframe = { ...HOURLY_SUMMARY, run_id: SUCCEEDED_RUN.id };

/** 三個時間框架，`as_of` 各不相同；1D 的偏向與其他相反，而且還沒有結構標籤。 */
export const SNAPSHOT: Snapshot = {
  symbol: "BTC-USDT-SWAP",
  timestamp: "2026-12-25T16:45:00Z",
  market_bias: "bearish",
  timeframes: {
    "15m": {
      ...HOURLY_SNAPSHOT,
      run_id: "bbbec35e-3669-425e-9021-13a782f6a9ca",
      as_of: "2026-12-25T16:45:00Z",
      bias: "bearish",
      internal_trend: "bearish",
      structure: "LH_LL",
      premium_discount: "discount",
      range_position: 0.2047804585643608,
      in_ote: true,
      mss: "bearish",
      displacement: "bearish",
      active_sessions: ["new_york_am", "silver_bullet_am"],
    },
    "1D": {
      ...HOURLY_SNAPSHOT,
      run_id: "2ab5c530-5c64-4e38-8700-4826b9eccf33",
      as_of: "2026-12-25T00:00:00Z",
      bias: "bearish",
      internal_trend: null,
      structure: null,
      premium_discount: null,
      range_position: null,
      in_ote: null,
      liquidity_sweep: false,
      sweep_type: null,
      fvg: false,
      fvg_type: null,
    },
    "1H": HOURLY_SNAPSHOT,
  },
};

/** 結果查詢的成功回應：`meta` 說明這些結果來自哪一次分析。 */
export function resultResponse(data: unknown, meta: ResultMeta = RESULT_META): StubResponse {
  return { status: 200, body: { success: true, data, error: null, meta } };
}

/** 後端回報失敗時的 envelope。 */
export function errorResponse(
  status: number,
  code: string,
  message: string,
  details: unknown = null,
): StubResponse {
  return { status, body: { success: false, data: null, error: { code, message, details }, meta: null } };
}

/** 這個標的 × 時間框架還沒有完成的分析時，結果查詢實際的回應。 */
export const NO_ANALYSIS_RESPONSE: StubResponse = errorResponse(
  404,
  "NOT_FOUND",
  "BTC-USDT-SWAP 1H 尚未有完成的分析，請先以 POST /analysis/run 建立",
);
