import { z } from "zod";

import { analysisRunStatusSchema, timestampSchema } from "./analysis";
import { qualityStatusSchema } from "./market";

/**
 * `/api/v1/datasets/*`、`/api/v1/analysis/setups` 與 `/api/v1/analysis/setup-definitions` 的資料契約。
 * 欄位以後端實際的回應為準（backend/app/schemas/dataset.py）；schema 是唯一來源，型別由它推導。
 *
 * 時間欄位的界線：
 * - Setup 與特徵都是 `detected_at`（Setup 成立）當下已經知道的內容。
 * - `label` 與 `invalidated_at` 是成立之後才發生的事（事後資訊），只能當作訓練目標或事後檢視。
 */

/** 建置與分析是同一種背景工作（backend/app/core/jobs.py）。決定輪詢與能不能讀取內容，所以不接受不認得的值。 */
export const datasetStatusSchema = analysisRunStatusSchema;

/** 樣本查詢可以指定的方向、切分與結果；回應裡的值只用來顯示，保留成字串。 */
export const TRADE_DIRECTIONS = ["long", "short"] as const;
export const SPLIT_ROLES = ["train", "validation", "test", "purged"] as const;
export const LABEL_OUTCOMES = [
  "tp_first",
  "sl_first",
  "time_expired",
  "cancelled",
  "invalid_setup",
  "incomplete",
] as const;

/** `GET /datasets/{id}/export` 支援的檔案格式。 */
export const EXPORT_FORMATS = ["csv", "parquet"] as const;

export type TradeDirection = (typeof TRADE_DIRECTIONS)[number];
export type SplitRole = (typeof SPLIT_ROLES)[number];
export type LabelOutcome = (typeof LABEL_OUTCOMES)[number];
export type ExportFormat = (typeof EXPORT_FORMATS)[number];

/** 建置當時各模組的版本。 */
export const moduleVersionsSchema = z.object({
  rule: z.string(),
  setup: z.string(),
  feature: z.string(),
  label: z.string(),
  dataset: z.string(),
});

export const qualityCheckSchema = z.object({
  /** 檢查項目的代碼；後端之後增加新的項目也照常顯示。 */
  name: z.string(),
  status: qualityStatusSchema,
  detail: z.string(),
});

export const datasetVersionSchema = z.object({
  id: z.string(),
  dataset_id: z.string(),
  name: z.string(),
  description: z.string().nullable(),
  version: z.number().int(),
  status: datasetStatusSchema,
  exchange: z.string(),
  symbols: z.array(z.string()),
  range_start: z.string(),
  range_end: z.string(),
  /** Setup 定義的名稱。 */
  definitions: z.array(z.string()),
  recipe_fingerprint: z.string(),
  versions: moduleVersionsSchema,
  /** 建好時才寫入；還沒建好的版本是 0，不是真的 0。 */
  setup_count: z.number().int(),
  sample_count: z.number().int(),
  quality_status: qualityStatusSchema.nullable(),
  source_data_version: z.string().nullable(),
  content_checksum: z.string().nullable(),
  attempts: z.number().int(),
  error_message: z.string().nullable(),
  requested_by: z.string(),
  created_at: z.string(),
  started_at: z.string().nullable(),
  finished_at: z.string().nullable(),
});

/** 一個商品 × 時間框架實際讀到的 K 線。 */
export const sourceSeriesSchema = z.object({
  bars: z.number().int(),
  first_bar_time: z.string().nullable(),
  /** 最後一根 K 線的開盤時間。 */
  last_bar_time: z.string().nullable(),
  missing_bars: z.number().int(),
  checksum: z.string().nullable(),
});

export const sourceFundingSchema = z.object({
  count: z.number().int(),
  first_time: z.string().nullable(),
  last_time: z.string().nullable(),
  checksum: z.string().nullable(),
});

export const sourceSymbolSchema = z.object({
  /** 時間框架 → 那一組 K 線。 */
  series: z.record(z.string(), sourceSeriesSchema),
  funding_rates: sourceFundingSchema,
});

/** 建置實際使用的資料（backend/app/services/dataset_build.py）。 */
export const sourceDataSchema = z.object({
  load_start: z.string(),
  load_end: z.string(),
  /** 商品 → 時間框架 → 規則引擎處理的根數。 */
  bars_processed: z.record(z.string(), z.record(z.string(), z.number().int())),
  symbols: z.record(z.string(), sourceSymbolSchema),
});

/** `GET /datasets/{id}`：多了完整展開的配方、實際使用的資料與品質檢查。 */
export const datasetVersionDetailSchema = datasetVersionSchema.extend({
  recipe: z.record(z.string(), z.unknown()),
  source_data: sourceDataSchema.nullable(),
  quality: z.array(qualityCheckSchema).nullable(),
});

/** 一組樣本的結果分布（backend/app/modules/datasets/statistics.py 的 `outcome_summary`）。 */
export const outcomeSummarySchema = z.object({
  samples: z.number().int(),
  /** 有成交的樣本。 */
  traded: z.number().int(),
  tp_first: z.number().int(),
  sl_first: z.number().int(),
  time_expired: z.number().int(),
  cancelled: z.number().int(),
  invalid_setup: z.number().int(),
  incomplete: z.number().int(),
  /** 停利 / 有成交的筆數；沒有成交的樣本時為 null。 */
  win_rate: z.number().nullable(),
  avg_r: z.number().nullable(),
  avg_r_net: z.number().nullable(),
});

const outcomeBreakdownSchema = z.record(z.string(), outcomeSummarySchema);

/** 切分的其中一段：結果分布加上這一段的時間範圍。 */
export const splitSegmentSchema = outcomeSummarySchema.extend({
  start: z.string(),
  end: z.string(),
});

export const datasetStatisticsContentSchema = z.object({
  setups: z.object({
    total: z.number().int(),
    by_status: z.record(z.string(), z.number().int()),
    by_symbol: z.record(z.string(), z.number().int()),
    by_definition: z.record(z.string(), z.record(z.string(), z.number().int())),
  }),
  samples: z.object({
    overall: outcomeSummarySchema,
    by_symbol: outcomeBreakdownSchema,
    by_definition: outcomeBreakdownSchema,
    by_timeframe: outcomeBreakdownSchema,
    by_direction: outcomeBreakdownSchema,
    by_session: outcomeBreakdownSchema,
    by_trend: outcomeBreakdownSchema,
    by_volatility: outcomeBreakdownSchema,
  }),
  splits: z.object({
    available: z.boolean(),
    /** 沒辦法切分時的原因。 */
    problem: z.string().nullable(),
    embargo_hours: z.number(),
    train: splitSegmentSchema.nullable(),
    validation: splitSegmentSchema.nullable(),
    test: splitSegmentSchema.nullable(),
    purged: z.number().int(),
    unassigned: z.number().int(),
  }),
  /** 有要求 walk-forward 時才有內容；畫面目前沒有呈現它。 */
  walk_forward: z.unknown(),
  class_balance: z.object({
    wins: z.number().int(),
    others: z.number().int(),
    win_share: z.number().nullable(),
    class_weights: z.object({ win: z.number(), other: z.number() }).nullable(),
  }),
  features: z.object({
    count: z.number().int(),
    names: z.array(z.string()),
    /** 只有部分定義才有的特徵 → 有它的定義。 */
    definition_specific: z.record(z.string(), z.array(z.string())),
    /** 有缺值的特徵 → 缺值比例（0 到 1）。 */
    missing_ratio: z.record(z.string(), z.number()),
  }),
  labels: z.object({
    /** 判定依據 → 筆數。 */
    resolution: z.record(z.string(), z.number().int()),
    with_notes: z.number().int(),
  }),
  period: z.object({
    first_detected_at: z.string().nullable(),
    last_detected_at: z.string().nullable(),
  }),
});

/** `GET /datasets/{id}/statistics`。這些是標籤的出現頻率，不是策略績效。 */
export const datasetStatisticsSchema = z.object({
  dataset_version_id: z.string(),
  statistics: datasetStatisticsContentSchema,
  quality: z.array(qualityCheckSchema),
  quality_status: qualityStatusSchema,
});

export const entryZoneSchema = z.object({
  low: z.number(),
  high: z.number(),
});

/**
 * Setup 成立之後的結果（Triple Barrier）。全部是事後資訊。
 * 結果、判定依據與切分的代碼只用來顯示，後端之後增加新的值也不應該讓整份回應失效。
 */
export const setupLabelSchema = z.object({
  outcome: z.string(),
  /** 有成交時：是否停利；沒成交時為 null。 */
  is_win: z.boolean().nullable(),
  entry_time: timestampSchema.nullable(),
  exit_time: timestampSchema.nullable(),
  exit_price: z.number().nullable(),
  /** 以風險（進場到停損的距離）為單位的結果；`_net` 已扣除手續費與滑價。 */
  realized_r: z.number().nullable(),
  realized_r_net: z.number().nullable(),
  mfe_r: z.number().nullable(),
  mae_r: z.number().nullable(),
  bars_to_entry: z.number().int().nullable(),
  bars_held: z.number().int().nullable(),
  seconds_to_exit: z.number().nullable(),
  /** 結果變成已知的時刻。 */
  label_end_time: timestampSchema.nullable(),
  resolution: z.string(),
  notes: z.array(z.string()),
  split: z.string().nullable(),
  purge_reason: z.string().nullable(),
  sample_weight: z.number().nullable(),
});

/** 交易 Setup：`/analysis/setups` 的每一筆，也是樣本的基礎。 */
export const setupSchema = z.object({
  setup_id: z.string(),
  dataset_version_id: z.string(),
  symbol: z.string(),
  timeframe: z.string(),
  setup_type: z.string(),
  model: z.string(),
  definition: z.string(),
  definition_version: z.string(),
  /** `long` / `short`。 */
  direction: z.string(),
  /** `valid` / `rejected` / `excluded`。 */
  status: z.string(),
  /** Setup 成立的時刻：完成這個型態的那根 K 線的收盤時間。 */
  detected_at: timestampSchema,
  /** 到這個時刻還沒成交就取消。 */
  expires_at: timestampSchema,
  /** 成立之後才發生（事後資訊）。 */
  invalidated_at: timestampSchema.nullable(),
  invalidation_reason: z.string().nullable(),
  entry_zone: entryZoneSchema,
  entry_price: z.number(),
  stop_loss: z.number(),
  take_profit: z.number(),
  /**
   * Setup 成立當下的價格（完成型態那根 K 線的收盤價）。
   * 回撤型的進場（Order Block Retest、OTE…）停利可能介於進場價與這個價格之間，這是正常的。
   */
  reference_price: z.number(),
  risk_reward: z.number(),
  htf_bias: z.string().nullable(),
  sessions: z.array(z.string()),
  trend_regime: z.string().nullable(),
  volatility_regime: z.string().nullable(),
  /** 每個條件當下成立與否。 */
  conditions: z.record(z.string(), z.boolean()),
  failed_required: z.array(z.string()),
  hit_exclusions: z.array(z.string()),
  optional_met: z.array(z.string()),
  evidence: z.record(z.string(), z.unknown()),
  /** 成立之後的結果（事後資訊）；被拒絕 / 排除的 Setup 是 null。 */
  label: setupLabelSchema.nullable(),
});

/** 樣本 = 有效的 Setup + 成立當下的特徵 + 標籤。 */
export const sampleSchema = setupSchema.extend({
  /** 特徵名稱 → 數值；當下還不知道的特徵是 null。 */
  features: z.record(z.string(), z.number().nullable()),
  feature_version: z.string(),
  source_data_version: z.string(),
});

/** `/analysis/setups` 的 `meta`：這些 Setup 來自哪一個資料集版本。 */
export const setupsMetaSchema = z.object({
  dataset_version_id: z.string(),
  /** 資料集的名稱。 */
  dataset: z.string(),
  /** 第幾版。 */
  dataset_version: z.number().int(),
  symbol: z.string(),
  exchange: z.string(),
  rule_version: z.string(),
  setup_version: z.string(),
  label_version: z.string(),
  recipe_fingerprint: z.string(),
  range_start: z.string(),
  range_end: z.string(),
  /** 符合條件的 Setup 超過 `limit`：回傳的只是最新的 `limit` 筆。 */
  truncated: z.boolean(),
});

/** `/datasets/{id}/samples` 的 `meta`：分頁資訊。 */
export const samplesMetaSchema = z.object({
  /** 符合條件的總筆數。 */
  total: z.number().int(),
  limit: z.number().int(),
  offset: z.number().int(),
});

/** 隨程式提供的 Setup 定義。 */
export const setupDefinitionSchema = z.object({
  name: z.string(),
  model: z.string(),
  version: z.string(),
  timeframe: z.string(),
  description: z.string(),
  setup_version: z.string(),
  fingerprint: z.string(),
  definition: z.record(z.string(), z.unknown()),
});

export type DatasetStatus = z.infer<typeof datasetStatusSchema>;
export type ModuleVersions = z.infer<typeof moduleVersionsSchema>;
export type QualityCheck = z.infer<typeof qualityCheckSchema>;
export type DatasetVersion = z.infer<typeof datasetVersionSchema>;
export type DatasetVersionDetail = z.infer<typeof datasetVersionDetailSchema>;
export type SourceSeries = z.infer<typeof sourceSeriesSchema>;
export type SourceData = z.infer<typeof sourceDataSchema>;
export type OutcomeSummary = z.infer<typeof outcomeSummarySchema>;
export type SplitSegment = z.infer<typeof splitSegmentSchema>;
export type DatasetStatisticsContent = z.infer<typeof datasetStatisticsContentSchema>;
export type DatasetStatistics = z.infer<typeof datasetStatisticsSchema>;
export type EntryZone = z.infer<typeof entryZoneSchema>;
export type SetupLabel = z.infer<typeof setupLabelSchema>;
export type Setup = z.infer<typeof setupSchema>;
export type Sample = z.infer<typeof sampleSchema>;
export type SetupsMeta = z.infer<typeof setupsMetaSchema>;
export type SamplesMeta = z.infer<typeof samplesMetaSchema>;
export type SetupDefinition = z.infer<typeof setupDefinitionSchema>;

/** `POST /api/v1/datasets/build` 的 `recipe`。沒有列出的欄位由後端使用預設值。 */
export interface DatasetRecipeRequest {
  exchange?: string;
  symbols: string[];
  /** 只收成立時間落在 `[start, end)` 的 Setup；帶時區的 ISO 8601 時間。 */
  start: string;
  end: string;
  /** 內建 Setup 定義的名稱。 */
  definitions: string[];
  warmup_days?: number;
  label?: { max_holding_bars: number };
  split?: { embargo_hours?: number; walk_forward_folds?: number };
}

/** `POST /api/v1/datasets/build` 的 body。 */
export interface DatasetBuildRequest {
  name: string;
  description?: string;
  recipe: DatasetRecipeRequest;
}

/** `GET /api/v1/datasets/{id}/samples` 的查詢條件；沒有指定的條件不會出現在網址上。 */
export interface SampleQuery {
  definition?: string;
  direction?: TradeDirection;
  split?: SplitRole;
  outcome?: LabelOutcome;
  /** 一頁幾筆（後端上限 1000）。 */
  limit: number;
  /** 從第幾筆開始（由 0 起算）。 */
  offset: number;
}

/** 一頁樣本，連同符合條件的總筆數。 */
export interface SamplePage {
  data: Sample[];
  meta: SamplesMeta;
}

/** `GET /api/v1/analysis/setups` 的查詢條件。 */
export interface SetupQuery {
  exchange: string;
  symbol: string;
  timeframe: string;
  /** 只看這個狀態的 Setup；省略時全部回傳。 */
  status?: string;
  /** 成立時間（`detected_at`）的視窗：`[start, end)`。 */
  start?: string;
  end?: string;
  /** 最多回傳幾筆（後端上限 5000）；超過時回傳最新的 `limit` 筆。 */
  limit: number;
}

/** 一次 Setup 查詢的內容，連同它所依據的資料集版本。 */
export interface SetupResult {
  data: Setup[];
  meta: SetupsMeta;
}
