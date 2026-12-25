import type {
  Candle,
  Capability,
  Coverage,
  MarketSymbol,
  QualityReport,
  SyncJob,
} from "@/types/market";

/**
 * 市場資料的測試專用資料，欄位與後端 `/api/v1/market/*` 的回應相同。
 * 只能被 *.test.ts(x) 匯入；畫面上的資料一律來自後端 API。
 */

export const MARKET_PATHS = {
  symbols: "/api/v1/market/symbols",
  coverage: "/api/v1/market/coverage",
  qualityReports: "/api/v1/market/quality-reports",
  syncJobs: "/api/v1/market/sync-jobs",
  capabilities: "/api/v1/market/capabilities",
  sync: "/api/v1/market/sync",
} as const;

export const BTC_SYMBOL: MarketSymbol = {
  exchange: "okx",
  symbol: "BTC-USDT-SWAP",
  market_type: "swap",
  base_asset: "BTC",
  quote_asset: "USDT",
  settle_asset: "USDT",
  contract_value: 0.01,
  contract_value_currency: "BTC",
  contract_multiplier: 1,
  tick_size: 0.1,
  lot_size: 0.01,
  min_order_size: 0.01,
  max_leverage: 100,
  listed_at: "2019-11-01T08:00:00Z",
  spec_synced_at: "2026-12-25T15:50:56Z",
  is_active: true,
};

/** 合約規格還沒有從交易所同步過的標的：規格欄位全部是 null。 */
export const UNSYNCED_SYMBOL: MarketSymbol = {
  exchange: "okx",
  symbol: "ETH-USDT-SWAP",
  market_type: "swap",
  base_asset: null,
  quote_asset: null,
  settle_asset: null,
  contract_value: null,
  contract_value_currency: null,
  contract_multiplier: null,
  tick_size: null,
  lot_size: null,
  min_order_size: null,
  max_leverage: null,
  listed_at: null,
  spec_synced_at: null,
  is_active: true,
};

export const MARKET_SYMBOLS: MarketSymbol[] = [BTC_SYMBOL, UNSYNCED_SYMBOL];

/** 後端依時間框架代碼的字母順序回傳：15m、1D、1H。 */
export const COVERAGE: Coverage[] = [
  {
    exchange: "okx",
    symbol: "BTC-USDT-SWAP",
    timeframe: "15m",
    first_open_time: "2026-01-01T00:00:00Z",
    last_open_time: "2026-12-25T15:45:00Z",
    total_rows: 34432,
    closed_rows: 34431,
  },
  {
    exchange: "okx",
    symbol: "BTC-USDT-SWAP",
    timeframe: "1D",
    first_open_time: "2024-01-01T00:00:00Z",
    last_open_time: "2026-12-25T00:00:00Z",
    total_rows: 1090,
    closed_rows: 1089,
  },
  {
    exchange: "okx",
    symbol: "BTC-USDT-SWAP",
    timeframe: "1H",
    first_open_time: "2024-01-01T00:00:00Z",
    last_open_time: "2026-12-25T16:00:00Z",
    total_rows: 26153,
    closed_rows: 26152,
  },
  {
    exchange: "okx",
    symbol: "ETH-USDT-SWAP",
    timeframe: "1H",
    first_open_time: "2024-01-01T00:00:00Z",
    last_open_time: "2026-12-25T15:00:00Z",
    total_rows: 26152,
    closed_rows: 26151,
  },
];

export const SUCCEEDED_JOB: SyncJob = {
  id: "11111111-1111-4111-8111-111111111111",
  exchange: "okx",
  symbol: "BTC-USDT-SWAP",
  data_type: "candles",
  timeframe: "1H",
  mode: "incremental",
  status: "succeeded",
  range_start: "2026-12-25T14:00:00Z",
  range_end: "2026-12-25T16:07:43Z",
  progress_cursor: "2026-12-25T16:00:00Z",
  rows_fetched: 3,
  rows_inserted: 1,
  rows_updated: 1,
  rows_rejected: 0,
  attempts: 1,
  error_message: null,
  created_at: "2026-12-25T16:07:43Z",
  started_at: "2026-12-25T16:07:43Z",
  finished_at: "2026-12-25T16:07:44Z",
};

export const FAILED_JOB: SyncJob = {
  ...SUCCEEDED_JOB,
  id: "22222222-2222-4222-8222-222222222222",
  symbol: "ETH-USDT-SWAP",
  mode: "backfill",
  status: "failed",
  range_start: "2026-11-01T00:00:00Z",
  range_end: "2026-12-01T00:00:00Z",
  progress_cursor: null,
  rows_fetched: 300,
  rows_inserted: 290,
  rows_updated: 0,
  rows_rejected: 10,
  error_message: "無法派送到背景工作佇列",
  created_at: "2026-12-25T15:00:00Z",
};

export const RUNNING_JOB: SyncJob = {
  ...SUCCEEDED_JOB,
  id: "33333333-3333-4333-8333-333333333333",
  status: "running",
  range_start: null,
  range_end: null,
  progress_cursor: null,
  rows_fetched: 0,
  rows_inserted: 0,
  rows_updated: 0,
  finished_at: null,
  created_at: "2026-12-25T16:42:13Z",
};

/** 沒有時間框架、也沒有區間的工作（合約規格的快照）。 */
export const SNAPSHOT_JOB: SyncJob = {
  ...SUCCEEDED_JOB,
  id: "44444444-4444-4444-8444-444444444444",
  data_type: "instrument",
  timeframe: null,
  mode: "snapshot",
  range_start: null,
  range_end: null,
  progress_cursor: null,
  created_at: "2026-12-25T15:50:56Z",
};

export const SYNC_JOBS: SyncJob[] = [SUCCEEDED_JOB, FAILED_JOB, SNAPSHOT_JOB];

export const PASS_REPORT: QualityReport = {
  id: 1,
  exchange: "okx",
  symbol: "BTC-USDT-SWAP",
  data_type: "candles",
  timeframe: "1H",
  sync_job_id: SUCCEEDED_JOB.id,
  range_start: "2026-11-01T00:00:00Z",
  range_end: "2026-12-01T00:00:00Z",
  checked_at: "2026-12-25T16:14:21Z",
  status: "pass",
  total_rows: 720,
  expected_rows: 720,
  missing_count: 0,
  duplicate_count: 0,
  invalid_count: 0,
  unclosed_count: 0,
  gaps: [],
  issues: [],
};

/** 有缺漏，而且有一根早該收盤卻還沒確認的 K 線。 */
export const WARN_REPORT: QualityReport = {
  ...PASS_REPORT,
  id: 2,
  status: "warn",
  total_rows: 715,
  missing_count: 5,
  unclosed_count: 1,
  gaps: [{ start: "2026-11-10T03:00:00Z", end: "2026-11-10T07:00:00Z", missing: 5 }],
  issues: [
    {
      open_time: "2026-11-30T23:00:00Z",
      code: "stale_unclosed",
      message: "收盤時間已過，但尚未確認為已收盤",
    },
  ],
};

/** 來源資料裡有被拒絕的 K 線，以及一列無法解析的匯入資料。 */
export const FAIL_REPORT: QualityReport = {
  ...PASS_REPORT,
  id: 3,
  symbol: "ETH-USDT-SWAP",
  status: "fail",
  total_rows: 718,
  invalid_count: 2,
  issues: [
    { open_time: "2026-11-05T12:00:00Z", code: "out_of_range", message: "數值超出可儲存的範圍" },
    { row: 42, code: "unparsable_row", message: "欄位數量不對" },
  ],
};

export const QUALITY_REPORTS: QualityReport[] = [FAIL_REPORT, WARN_REPORT, PASS_REPORT];

export const CAPABILITIES: Capability[] = [
  { capability: "candles", supported: true, note: "單次最多 300 根" },
  { capability: "ticker", supported: true, note: "" },
  { capability: "liquidations", supported: false, note: "adapter 尚未實作" },
];

const MS_PER_HOUR = 3_600_000;

/** 2026-12-25 12:00 UTC */
export const CANDLES_START_MS = Date.UTC(2026, 11, 25, 12);

/**
 * 產生連續的 1H K 線，由舊到新。數值由索引算出來，只為了讓每一根都不一樣。
 *
 * @param count 根數
 * @param startMs 第一根的開盤時間（epoch 毫秒）
 */
export function makeHourlyCandles(count: number, startMs: number = CANDLES_START_MS): Candle[] {
  return Array.from({ length: count }, (_, index) => {
    const openMs = startMs + index * MS_PER_HOUR;
    const open = 49_000 + index * 10;

    return {
      open_time: new Date(openMs).toISOString(),
      close_time: new Date(openMs + MS_PER_HOUR).toISOString(),
      open,
      high: open + 30,
      low: open - 20,
      close: open + 5,
      volume: 100 + index,
      quote_volume: (100 + index) * open,
      is_closed: true,
    };
  });
}

/** 12:00、13:00、14:00 三根已收盤的 K 線。 */
export const CLOSED_CANDLES: Candle[] = makeHourlyCandles(3);

/** 15:00 開盤、還沒收盤的 K 線。 */
export const UNCLOSED_CANDLE: Candle = {
  ...makeHourlyCandles(1, CANDLES_START_MS + 3 * MS_PER_HOUR)[0],
  is_closed: false,
};
