import type {
  DatasetStatistics,
  DatasetVersion,
  DatasetVersionDetail,
  OutcomeSummary,
  Sample,
  SamplesMeta,
  Setup,
  SetupDefinition,
  SetupLabel,
  SetupsMeta,
} from "@/types/dataset";

import type { StubResponse } from "./stubBackend";

/**
 * 資料集功能的測試專用資料，欄位與後端 `/api/v1/datasets/*`、`/api/v1/analysis/setups` 的回應相同。
 * 只能被 *.test.ts(x) 匯入；畫面上的資料一律來自後端 API。
 */

export const DATASET_PATHS = {
  list: "/api/v1/datasets",
  build: "/api/v1/datasets/build",
  definitions: "/api/v1/analysis/setup-definitions",
} as const;

export function datasetPath(versionId: string): string {
  return `${DATASET_PATHS.list}/${versionId}`;
}

export function datasetRetryPath(versionId: string): string {
  return `${datasetPath(versionId)}/retry`;
}

export function statisticsPath(versionId: string): string {
  return `${datasetPath(versionId)}/statistics`;
}

/** 樣本查詢的路徑；`query` 是不含問號的查詢字串。 */
export function samplesPath(versionId: string, query = "limit=25&offset=0"): string {
  return `${datasetPath(versionId)}/samples?${query}`;
}

/** K 線圖查詢 Setup 的路徑：BTC-USDT-SWAP 1H、只看有效的、視窗是 12:00 到 15:00 那三根 K 線。 */
export const CHART_SETUPS_PATH =
  "/api/v1/analysis/setups?exchange=okx&symbol=BTC-USDT-SWAP&timeframe=1H&limit=5000" +
  "&status=valid&start=2026-12-25T12%3A00%3A00.000Z&end=2026-12-25T15%3A00%3A01.000Z";

/** 建好的版本：品質檢查有一項警告。 */
export const BUILT_VERSION: DatasetVersion = {
  id: "5d2f1c9a-7b3e-4a51-9c0d-2e8f6a4b1c77",
  dataset_id: "0c9e8d7f-6a5b-4c3d-8e2f-1a0b9c8d7e6f",
  name: "btc-eth-2026",
  description: "BTC 與 ETH 的 Order Block 回測與 Sweep 模型",
  version: 2,
  status: "succeeded",
  exchange: "okx",
  symbols: ["BTC-USDT-SWAP", "ETH-USDT-SWAP"],
  range_start: "2026-06-01T00:00:00Z",
  range_end: "2026-12-26T00:00:00Z",
  definitions: ["order_block_retest_1h", "sweep_mss_fvg_15m"],
  recipe_fingerprint: "9f2c41d07ab35e68",
  versions: { rule: "1.0.0", setup: "1.1.0", feature: "1.0.0", label: "1.2.0", dataset: "1.0.0" },
  setup_count: 45,
  sample_count: 20,
  quality_status: "warn",
  source_data_version: "3b7e0f5c1d9a48e2b6c4f0a7d5e3912c8f6b4a0e7d1c5939a2b8f6e4d0c7a1b5",
  content_checksum: "e41c7a9d2b5f8036c1e7a4d9b2f5803c6e1a7d4b9f2c5806e3a1d7b4f9c2e580",
  attempts: 1,
  error_message: null,
  requested_by: "admin",
  created_at: "2026-12-25T16:20:00Z",
  started_at: "2026-12-25T16:20:03Z",
  finished_at: "2026-12-25T16:24:41Z",
};

/** 剛建立、還沒開始建置的版本：筆數、品質與雜湊都還不存在。 */
export const PENDING_VERSION: DatasetVersion = {
  ...BUILT_VERSION,
  id: "11111111-aaaa-4aaa-8aaa-111111111111",
  version: 3,
  status: "pending",
  setup_count: 0,
  sample_count: 0,
  quality_status: null,
  source_data_version: null,
  content_checksum: null,
  attempts: 0,
  created_at: "2026-12-25T18:10:00Z",
  started_at: null,
  finished_at: null,
};

export const RUNNING_VERSION: DatasetVersion = {
  ...PENDING_VERSION,
  id: "22222222-bbbb-4bbb-8bbb-222222222222",
  name: "btc-ote",
  description: null,
  version: 1,
  status: "running",
  symbols: ["BTC-USDT-SWAP"],
  definitions: ["ote_entry_1h"],
  attempts: 1,
  started_at: "2026-12-25T18:10:02Z",
};

export const FAILED_VERSION: DatasetVersion = {
  ...PENDING_VERSION,
  id: "33333333-cccc-4ccc-8ccc-333333333333",
  version: 1,
  status: "failed",
  attempts: 1,
  error_message: "無法派送到背景工作佇列",
  created_at: "2026-12-25T15:00:00Z",
  finished_at: "2026-12-25T15:00:01Z",
};

/** 失敗的版本重新執行之後，後端回傳的內容：回到等待中，錯誤訊息清掉。 */
export const RETRIED_VERSION: DatasetVersion = {
  ...FAILED_VERSION,
  status: "pending",
  error_message: null,
  finished_at: null,
};

/** 後端的順序：最新的在前。 */
export const DATASET_VERSIONS: DatasetVersion[] = [BUILT_VERSION, FAILED_VERSION];

const RECIPE = {
  versions: BUILT_VERSION.versions,
  exchange: "okx",
  symbols: BUILT_VERSION.symbols,
  start: BUILT_VERSION.range_start,
  end: BUILT_VERSION.range_end,
  warmup_days: 90,
  definitions: [{ name: "order_block_retest_1h" }, { name: "sweep_mss_fvg_15m" }],
  smc_configs: {},
  label: {
    fill_rule: "through",
    cost_per_side_pct: 0.06,
    max_holding_bars: 96,
    lower_timeframes: { "15m": "5m", "1H": "15m" },
  },
  split: {
    train: 0.7,
    validation: 0.15,
    test: 0.15,
    embargo_hours: 24,
    walk_forward_folds: 0,
    walk_forward_min_train: 0.5,
    walk_forward_mode: "expanding",
  },
};

export const BUILT_DETAIL: DatasetVersionDetail = {
  ...BUILT_VERSION,
  recipe: RECIPE,
  source_data: {
    load_start: "2026-03-03T00:00:00Z",
    load_end: "2026-12-30T04:00:00Z",
    bars_processed: {
      "BTC-USDT-SWAP": { "15m": 28900, "1H": 7225 },
      "ETH-USDT-SWAP": { "1H": 7225 },
    },
    symbols: {
      "BTC-USDT-SWAP": {
        series: {
          "15m": {
            bars: 28900,
            first_bar_time: "2026-03-03T00:00:00Z",
            last_bar_time: "2026-12-25T15:45:00Z",
            missing_bars: 0,
            checksum: "c15mc15mc15mc15m",
          },
          "1H": {
            bars: 7225,
            first_bar_time: "2026-03-03T00:00:00Z",
            last_bar_time: "2026-12-25T15:00:00Z",
            missing_bars: 2,
            checksum: "c1hc1hc1hc1hc1hc",
          },
        },
        funding_rates: {
          count: 894,
          first_time: "2026-03-03T00:00:00Z",
          last_time: "2026-12-25T08:00:00Z",
          checksum: "fundfundfundfund",
        },
      },
      "ETH-USDT-SWAP": {
        series: {
          "1H": {
            bars: 7225,
            first_bar_time: "2026-03-03T00:00:00Z",
            last_bar_time: "2026-12-25T15:00:00Z",
            missing_bars: 0,
            checksum: "e1he1he1he1he1he",
          },
        },
        funding_rates: { count: 0, first_time: null, last_time: null, checksum: "emptyemptyempty0" },
      },
    },
  },
  quality: [
    { name: "time_order", status: "pass", detail: "樣本依成立時間排序，沒有重複" },
    { name: "train_size", status: "warn", detail: "訓練集只有 14 筆樣本，少於建議的 200 筆" },
    { name: "source_gaps", status: "warn", detail: "BTC-USDT-SWAP 1H 缺 2 根" },
  ],
};

/** 沒有建好的版本：只有配方，沒有資料來源與品質檢查。 */
export const FAILED_DETAIL: DatasetVersionDetail = {
  ...FAILED_VERSION,
  recipe: RECIPE,
  source_data: null,
  quality: null,
};

function summary(patch: Partial<OutcomeSummary>): OutcomeSummary {
  return {
    samples: 0,
    traded: 0,
    tp_first: 0,
    sl_first: 0,
    time_expired: 0,
    cancelled: 0,
    invalid_setup: 0,
    incomplete: 0,
    win_rate: null,
    avg_r: null,
    avg_r_net: null,
    ...patch,
  };
}

const OVERALL = summary({
  samples: 20,
  traded: 16,
  tp_first: 6,
  sl_first: 8,
  time_expired: 2,
  cancelled: 3,
  incomplete: 1,
  win_rate: 0.375,
  avg_r: 0.125,
  avg_r_net: 0.02,
});

const ORDER_BLOCK_SUMMARY = summary({
  samples: 12,
  traded: 10,
  tp_first: 4,
  sl_first: 5,
  time_expired: 1,
  cancelled: 2,
  win_rate: 0.4,
  avg_r: 0.2,
  avg_r_net: 0.12,
});

const SWEEP_SUMMARY = summary({
  samples: 8,
  traded: 6,
  tp_first: 2,
  sl_first: 3,
  time_expired: 1,
  cancelled: 1,
  incomplete: 1,
  win_rate: 1 / 3,
  avg_r: -0.05,
  avg_r_net: -0.13,
});

export const DATASET_STATISTICS: DatasetStatistics = {
  dataset_version_id: BUILT_VERSION.id,
  statistics: {
    setups: {
      total: 45,
      by_status: { valid: 20, rejected: 22, excluded: 3 },
      by_symbol: { "BTC-USDT-SWAP": 30, "ETH-USDT-SWAP": 15 },
      by_definition: {
        order_block_retest_1h: { valid: 12, rejected: 13, excluded: 2 },
        sweep_mss_fvg_15m: { valid: 8, rejected: 9, excluded: 1 },
      },
    },
    samples: {
      overall: OVERALL,
      by_symbol: { "BTC-USDT-SWAP": ORDER_BLOCK_SUMMARY, "ETH-USDT-SWAP": SWEEP_SUMMARY },
      by_definition: {
        order_block_retest_1h: ORDER_BLOCK_SUMMARY,
        sweep_mss_fvg_15m: SWEEP_SUMMARY,
      },
      by_timeframe: { "15m": SWEEP_SUMMARY, "1H": ORDER_BLOCK_SUMMARY },
      by_direction: { long: ORDER_BLOCK_SUMMARY, short: SWEEP_SUMMARY },
      by_session: {
        london: SWEEP_SUMMARY,
        new_york: ORDER_BLOCK_SUMMARY,
        none: summary({ samples: 2, cancelled: 2 }),
      },
      by_trend: { bull_trend: ORDER_BLOCK_SUMMARY, sideway: SWEEP_SUMMARY },
      by_volatility: { high_volatility: SWEEP_SUMMARY, normal_volatility: ORDER_BLOCK_SUMMARY },
    },
    splits: {
      available: true,
      problem: null,
      embargo_hours: 24,
      train: {
        ...summary({ samples: 14, traded: 11, tp_first: 4, sl_first: 6, time_expired: 1, cancelled: 3, win_rate: 4 / 11, avg_r: 0.09, avg_r_net: 0.01 }),
        start: "2026-06-03T09:00:00Z",
        end: "2026-10-18T21:00:00Z",
      },
      validation: {
        ...summary({ samples: 3, traded: 3, tp_first: 1, sl_first: 1, time_expired: 1, win_rate: 1 / 3, avg_r: 0.3, avg_r_net: 0.22 }),
        start: "2026-10-21T02:00:00Z",
        end: "2026-11-20T14:00:00Z",
      },
      test: {
        ...summary({ samples: 2, traded: 2, tp_first: 1, sl_first: 1, win_rate: 0.5, avg_r: 0.5, avg_r_net: 0.42 }),
        start: "2026-11-23T08:00:00Z",
        end: "2026-12-24T19:00:00Z",
      },
      purged: 1,
      unassigned: 0,
    },
    walk_forward: null,
    class_balance: {
      wins: 4,
      others: 7,
      win_share: 4 / 11,
      class_weights: { win: 1.375, other: 11 / 14 },
    },
    features: {
      count: 3,
      names: ["atr_ratio", "cond_liquidity_sweep", "htf_range_position"],
      definition_specific: { cond_liquidity_sweep: ["sweep_mss_fvg_15m"] },
      missing_ratio: { htf_range_position: 0.05 },
    },
    labels: {
      resolution: { bar: 12, conservative_same_bar: 2, lower_timeframe: 5, not_filled: 1 },
      with_notes: 2,
    },
    period: {
      first_detected_at: "2026-06-03T09:00:00Z",
      last_detected_at: "2026-12-25T14:00:00Z",
    },
  },
  quality: BUILT_DETAIL.quality ?? [],
  quality_status: "warn",
};

const WINNING_LABEL: SetupLabel = {
  outcome: "tp_first",
  is_win: true,
  entry_time: "2026-12-25T14:00:00Z",
  exit_time: "2026-12-25T15:00:00Z",
  exit_price: 49080,
  realized_r: 2,
  realized_r_net: 1.94,
  mfe_r: 2.1,
  mae_r: -0.3,
  bars_to_entry: 1,
  bars_held: 1,
  seconds_to_exit: 3600,
  label_end_time: "2026-12-25T15:00:00Z",
  resolution: "bar",
  notes: [],
  split: "train",
  purge_reason: null,
  sample_weight: 1,
};

/**
 * 12:00 那根收盤時（13:00）成立的做多 Setup：14:00 成交，15:00 停利。
 * 對齊 `CLOSED_CANDLES` 的三根 1H K 線。
 */
export const LONG_SETUP: Setup = {
  setup_id: "a1b2c3d4e5f60718",
  dataset_version_id: BUILT_VERSION.id,
  symbol: "BTC-USDT-SWAP",
  timeframe: "1H",
  setup_type: "ORDER_BLOCK_RETEST",
  model: "order_block_retest",
  definition: "order_block_retest_1h",
  definition_version: "1.0.0",
  direction: "long",
  status: "valid",
  detected_at: "2026-12-25T13:00:00Z",
  expires_at: "2026-12-26T13:00:00Z",
  invalidated_at: null,
  invalidation_reason: null,
  entry_zone: { low: 48990, high: 49010 },
  entry_price: 49000,
  stop_loss: 48960,
  take_profit: 49080,
  // 12:00 那根的收盤價：成立當下價格在進場價上方，要等回撤才會成交。
  reference_price: 49005,
  risk_reward: 2,
  htf_bias: "bullish",
  sessions: ["new_york", "new_york_killzone"],
  trend_regime: "bull_trend",
  volatility_regime: "normal_volatility",
  conditions: { htf_bias_aligned: true, displacement: true, in_killzone: true, news_window: false },
  failed_required: [],
  hit_exclusions: [],
  optional_met: ["in_killzone"],
  evidence: { order_block_id: 11042 },
  label: WINNING_LABEL,
};

/** 13:00 那根收盤時（14:00）成立的做空 Setup：一直沒有成交，15:00 取消。 */
export const UNFILLED_SETUP: Setup = {
  ...LONG_SETUP,
  setup_id: "b2c3d4e5f6071829",
  setup_type: "OTE_ENTRY",
  model: "ote_entry",
  definition: "ote_entry_1h",
  direction: "short",
  detected_at: "2026-12-25T14:00:00Z",
  expires_at: "2026-12-25T15:00:00Z",
  entry_zone: { low: 49050, high: 49070 },
  entry_price: 49060,
  stop_loss: 49100,
  take_profit: 48980,
  // 13:00 那根的收盤價。
  reference_price: 49015,
  htf_bias: null,
  sessions: [],
  trend_regime: null,
  volatility_regime: null,
  conditions: { htf_bias_aligned: false, displacement: true },
  optional_met: [],
  evidence: {},
  label: {
    ...WINNING_LABEL,
    outcome: "cancelled",
    is_win: null,
    entry_time: null,
    exit_time: null,
    exit_price: null,
    realized_r: null,
    realized_r_net: null,
    mfe_r: null,
    mae_r: null,
    bars_to_entry: null,
    bars_held: null,
    seconds_to_exit: null,
    resolution: "not_filled",
    notes: ["到期前價格沒有回到進場區域"],
    split: "validation",
  },
};

/** 結果還不知道的 Setup：資料到此為止，而且成立之後進場區域已經失效。 */
export const OPEN_SETUP: Setup = {
  ...LONG_SETUP,
  setup_id: "c3d4e5f607182930",
  detected_at: "2026-12-25T14:00:00Z",
  expires_at: "2026-12-26T14:00:00Z",
  invalidated_at: "2026-12-25T15:00:00Z",
  invalidation_reason: "entry_zone_invalidated",
  reference_price: 49015,
  label: {
    ...WINNING_LABEL,
    outcome: "incomplete",
    is_win: null,
    entry_time: null,
    exit_time: null,
    exit_price: null,
    realized_r: null,
    realized_r_net: null,
    mfe_r: null,
    mae_r: null,
    bars_to_entry: null,
    bars_held: null,
    seconds_to_exit: null,
    label_end_time: null,
    resolution: "insufficient_data",
    split: null,
  },
};

export const CHART_SETUPS: Setup[] = [LONG_SETUP, UNFILLED_SETUP];

export const SETUPS_META: SetupsMeta = {
  dataset_version_id: BUILT_VERSION.id,
  dataset: BUILT_VERSION.name,
  dataset_version: BUILT_VERSION.version,
  symbol: "BTC-USDT-SWAP",
  exchange: "okx",
  rule_version: "1.0.0",
  setup_version: "1.1.0",
  label_version: "1.2.0",
  recipe_fingerprint: BUILT_VERSION.recipe_fingerprint,
  range_start: BUILT_VERSION.range_start,
  range_end: BUILT_VERSION.range_end,
  truncated: false,
};

export const LONG_SAMPLE: Sample = {
  ...LONG_SETUP,
  features: { atr_ratio: 1.25, htf_range_position: 0.32, cond_liquidity_sweep: null },
  feature_version: "1.0.0",
  source_data_version: BUILT_VERSION.source_data_version ?? "",
};

export const UNFILLED_SAMPLE: Sample = {
  ...UNFILLED_SETUP,
  features: { atr_ratio: 0.8, htf_range_position: null, cond_liquidity_sweep: 1 },
  feature_version: "1.0.0",
  source_data_version: BUILT_VERSION.source_data_version ?? "",
};

export const SAMPLES: Sample[] = [LONG_SAMPLE, UNFILLED_SAMPLE];

export const SAMPLES_META: SamplesMeta = { total: 2, limit: 25, offset: 0 };

export const SETUP_DEFINITIONS: SetupDefinition[] = [
  {
    name: "order_block_retest_1h",
    model: "order_block_retest",
    version: "1.0.0",
    timeframe: "1H",
    description: "趨勢方向上回測尚未被觸及的 Order Block",
    setup_version: "1.1.0",
    fingerprint: "0b1h0b1h0b1h0b1h",
    definition: { name: "order_block_retest_1h", timeframe: "1H" },
  },
  {
    name: "sweep_mss_fvg_15m",
    model: "sweep_mss_fvg",
    version: "1.0.0",
    timeframe: "15m",
    description: "流動性被掃之後出現 MSS，回到 FVG 進場",
    setup_version: "1.1.0",
    fingerprint: "5w335w335w335w33",
    definition: { name: "sweep_mss_fvg_15m", timeframe: "15m" },
  },
];

/** 帶 `meta` 的成功回應（樣本的分頁資訊、Setup 的來源）。 */
export function metaResponse(data: unknown, meta: unknown, status = 200): StubResponse {
  return { status, body: { success: true, data, error: null, meta } };
}

function failure(status: number, code: string, message: string, details: unknown): StubResponse {
  return { status, body: { success: false, data: null, error: { code, message, details }, meta: null } };
}

/** 標的存在，但沒有任何建好的資料集包含它時，`/analysis/setups` 實際的回應。 */
export const NO_DATASET_RESPONSE: StubResponse = failure(
  404,
  "NOT_FOUND",
  "沒有任何建好的資料集包含 BTC-USDT-SWAP，請先以 POST /datasets/build 建立",
  { reason: "NO_COMPLETED_DATASET" },
);

/** 版本已經建好時，重新執行實際的回應。 */
export const ALREADY_BUILT_RESPONSE: StubResponse = failure(
  409,
  "DATASET_ALREADY_BUILT",
  "這個版本已經建好，不能重新執行",
  null,
);
