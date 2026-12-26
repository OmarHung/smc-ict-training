import { z } from "zod";

import { analysisRunStatusSchema } from "./analysis";

/**
 * `/api/v1/backtests/*` 的資料契約。
 * 欄位以後端實際的回應為準（backend/app/schemas/backtest.py）；schema 是唯一來源，型別由它推導。
 *
 * 名稱的意思：
 * - 沒有特別註明的金額、報酬率與 R 都已扣除交易成本（手續費、滑價與點差、資金費率）。
 * - 名稱帶 `gross` 或 `before_costs` 的是沒有扣成本的數字，只當作對照。
 * - `verdict` 是唯一的結論，只根據樣本外的期間；`in_sample_trades` 大於 0 代表整體績效高估。
 *
 * 績效報告與基準比較（`metrics`、`comparison`）、儲存的設定與資料來源是後端以 JSON 儲存的深層結構：
 * 這裡每個欄位都可以缺少或是 null（一律整理成 null），畫面上顯示「—」；型別不對才算回應有問題。
 */

/** 回測與分析是同一種背景工作（backend/app/core/jobs.py）。決定輪詢，所以不接受不認得的值。 */
export const backtestJobStatusSchema = analysisRunStatusSchema;

/** 純規則策略（基準）的代號；每個回測一定有。 */
export const BASELINE_VARIANT = "rule";

/** 深層報告裡的欄位：缺少或是 null 都當成「沒有資料」（null）。 */
function lenient<Schema extends z.ZodType>(schema: Schema) {
  return schema.nullish().transform((value) => value ?? null);
}

const optionalNumber = lenient(z.number());
const optionalText = lenient(z.string());
const optionalFlag = lenient(z.boolean());
const optionalTexts = lenient(z.array(z.string()));
const optionalCounts = lenient(z.record(z.string(), z.number()));

/** 一個策略在清單裡的摘要：最重要的幾個數字與結論。 */
export const backtestResultSummarySchema = z.object({
  id: z.string(),
  /** `rule`（基準）或 `ai:<model_id>`。 */
  variant: z.string(),
  label: z.string(),
  is_baseline: z.boolean(),
  model_id: z.string().nullable(),
  /** AI 過濾的門檻；基準沒有。 */
  threshold: z.number().nullable(),
  /** 績效是否已扣除交易成本；後端保證是 true，不是的話畫面要說出來。 */
  costs_included: z.boolean(),
  trade_count: z.number().int(),
  /** 交易不到 30 筆（後端判定）：統計量的不確定性很大，不能當作策略有效或無效的證據。 */
  is_small_sample: z.boolean(),
  net_profit: z.number(),
  total_return_pct: z.number(),
  max_drawdown_pct: z.number(),
  /** 0 到 1 的比例；沒有交易時是 null。 */
  win_rate: z.number().nullable(),
  profit_factor: z.number().nullable(),
  average_r: z.number().nullable(),
  sharpe: z.number().nullable(),
  /** 與基準比較的結論（只看樣本外）；基準本身沒有。後端之後新增的值照常顯示代碼。 */
  verdict: z.string().nullable(),
  out_of_sample_from: z.string().nullable(),
  /** Setup 成立在模型看過的期間的交易筆數；大於 0 代表整體績效包含模型看過答案的期間。 */
  in_sample_trades: z.number().int().nullable(),
  checksum: z.string(),
});

export const backtestJobSchema = z.object({
  id: z.string(),
  status: backtestJobStatusSchema,
  /** 執行到哪一步（loading / detecting / simulating / saving）；只有執行中與失敗的工作有值。 */
  stage: z.string().nullable(),
  name: z.string(),
  exchange: z.string(),
  symbols: z.array(z.string()),
  range_start: z.string(),
  range_end: z.string(),
  spec_fingerprint: z.string(),
  backtest_version: z.string(),
  /** 每個策略的摘要；還沒有成功時是空的。 */
  results: z.array(backtestResultSummarySchema),
  attempts: z.number().int(),
  error_message: z.string().nullable(),
  requested_by: z.string(),
  created_at: z.string(),
  started_at: z.string().nullable(),
  finished_at: z.string().nullable(),
});

/** 信賴區間的上下界。 */
const rangeSchema = z.object({ low: optionalNumber, high: optionalNumber });

/** 拔靴法的信賴區間：平均值與上下界，以及是怎麼算的。 */
const bootstrapIntervalSchema = z.object({
  low: optionalNumber,
  high: optionalNumber,
  mean: optionalNumber,
  rounds: optionalNumber,
  block_length: optionalNumber,
  confidence_level: optionalNumber,
});

/** 一組交易的統計（整體、多 / 空、基準比較的各組都是這個形狀）。 */
const tradeStatsShape = {
  trades: optionalNumber,
  wins: optionalNumber,
  losses: optionalNumber,
  breakeven: optionalNumber,
  win_rate: optionalNumber,
  win_rate_interval: lenient(rangeSchema),
  net_profit: optionalNumber,
  /** 只看價格的損益，沒有扣成本。 */
  gross_profit_before_costs: optionalNumber,
  fees: optionalNumber,
  slippage: optionalNumber,
  funding: optionalNumber,
  profit_factor: optionalNumber,
  expectancy: optionalNumber,
  average_r: optionalNumber,
  average_r_before_costs: optionalNumber,
  total_r: optionalNumber,
  average_win_r: optionalNumber,
  average_loss_r: optionalNumber,
  average_holding_seconds: optionalNumber,
  is_small_sample: optionalFlag,
};

export const tradeStatsSchema = z.object(tradeStatsShape);

/** 算不出來的比值是 `value: null` 加上原因，不是一個看起來正常的數字。 */
const ratioSchema = z.object({ value: optionalNumber, reason: optionalText });

const costBreakdownSchema = z.object({
  fees: optionalNumber,
  slippage: optionalNumber,
  funding: optionalNumber,
  total: optionalNumber,
  fees_return_pct: optionalNumber,
  slippage_return_pct: optionalNumber,
  funding_return_pct: optionalNumber,
  total_return_pct: optionalNumber,
  average_cost_r: optionalNumber,
  share_of_gross_profit_pct: optionalNumber,
});

const monthlyReturnSchema = z.object({
  /** `YYYY-MM`（UTC）。 */
  month: z.string(),
  start_equity: optionalNumber,
  end_equity: optionalNumber,
  net_profit: optionalNumber,
  return_pct: optionalNumber,
  trades: optionalNumber,
});

/** 一個策略完整的績效報告（backend/app/modules/backtesting/metrics.py 的 `compute_metrics`）。 */
export const backtestMetricsSchema = z.object({
  ...tradeStatsShape,
  costs_included: optionalFlag,
  initial_equity: optionalNumber,
  final_equity: optionalNumber,
  total_return_pct: optionalNumber,
  /** 只看價格的報酬率，沒有扣成本（對照用）。 */
  total_return_before_costs_pct: optionalNumber,
  days: optionalNumber,
  average_r_interval: lenient(bootstrapIntervalSchema),
  best_trade_r: optionalNumber,
  worst_trade_r: optionalNumber,
  median_holding_seconds: optionalNumber,
  max_consecutive_wins: optionalNumber,
  max_consecutive_losses: optionalNumber,
  max_drawdown_pct: optionalNumber,
  max_drawdown_amount: optionalNumber,
  max_drawdown_peak_time: optionalText,
  max_drawdown_trough_time: optionalText,
  /** 權益回到先前高點的時間；還沒有回復時是 null。 */
  max_drawdown_recovered_at: optionalText,
  sharpe: lenient(ratioSchema),
  sortino: lenient(ratioSchema),
  calmar: lenient(ratioSchema),
  costs: lenient(costBreakdownSchema),
  long: lenient(tradeStatsSchema),
  short: lenient(tradeStatsSchema),
  monthly_returns: lenient(z.array(monthlyReturnSchema)),
  forced_exits: optionalNumber,
  /** 送進決策引擎的 Setup 數。 */
  signals: optionalNumber,
  /** 決策結果 → 次數（`buy`、`reject:setup_rules`…）。 */
  decisions: optionalCounts,
  /** 進場單最後的結果 → 次數（`filled`、`expired`…）。 */
  orders: optionalCounts,
  funding_settlements: optionalNumber,
  /** 停損移動（保本、移動停損）的次數；回測引擎 1.1.0 之前的報告沒有這個數字。 */
  stop_moves: optionalNumber,
  /** 其中那一根撮合 K 線的價格也到過新停損價的次數（停損每根收盤才更新，下一根才生效）。 */
  stop_moves_retraced: optionalNumber,
  /** 風險限制讓策略停止開新倉的時間。 */
  halted_at: optionalText,
  /** 帳戶權益歸零的時間。 */
  depleted_at: optionalText,
  /** 算不出來的指標 → 原因。 */
  unavailable: lenient(z.record(z.string(), z.string())),
  warnings: optionalTexts,
});

/** 基準比較的一段（整段回測，或只有樣本外）。 */
const comparisonSegmentSchema = z.object({
  baseline: lenient(tradeStatsSchema),
  filtered: lenient(tradeStatsSchema),
  /** 基準的交易裡被模型留下的筆數。 */
  kept: optionalNumber,
  /** 基準的交易裡被模型濾掉的那些的統計。 */
  removed: lenient(tradeStatsSchema),
  /** 過濾之後才交易到、基準沒有交易的筆數。 */
  added: optionalNumber,
  average_r_change: optionalNumber,
  net_profit_change: optionalNumber,
  win_rate_change: optionalNumber,
  /** 挑選的提升：被留下的交易的平均淨 R 減掉全部交易的平均淨 R，附信賴區間。 */
  selection_lift: lenient(bootstrapIntervalSchema),
  verdict: optionalText,
});

/** AI 過濾與基準的比較（backend/app/modules/backtesting/report.py 的 `compare_with_baseline`）。 */
export const backtestComparisonSchema = z.object({
  out_of_sample_from: optionalText,
  /**
   * 模型看過的期間從什麼時候開始：在這個時刻之前成立的 Setup 也算樣本外（往回測）。
   * null 代表後端不知道（或這份結果是這個欄位出現之前存下來的）：`out_of_sample_from` 之前的一律算看過。
   */
  in_sample_from: optionalText,
  /** 唯一的結論，只根據樣本外。 */
  verdict: optionalText,
  /** 結論的依據；`out_of_sample` 或 null（沒有可以當作證據的比較）。 */
  evidence: optionalText,
  /** 整段回測；包含樣本內的交易時 `verdict` 是 null（不下結論）。 */
  all: lenient(comparisonSegmentSchema),
  out_of_sample: lenient(comparisonSegmentSchema),
  in_sample_baseline_trades: optionalNumber,
  in_sample_filtered_trades: optionalNumber,
});

export const backtestResultSchema = backtestResultSummarySchema.extend({
  metrics: backtestMetricsSchema,
  /** 基準本身沒有比較。 */
  comparison: lenient(backtestComparisonSchema),
});

const specDefinitionSchema = z.object({
  name: optionalText,
  timeframe: optionalText,
  description: optionalText,
});

/** 儲存的回測設定裡，畫面上會用到的部分（含後端補上的預設值）。 */
export const backtestSpecSchema = z.object({
  warmup_days: optionalNumber,
  versions: lenient(z.record(z.string(), z.string())),
  definitions: lenient(z.array(specDefinitionSchema)),
  ai_filters: lenient(z.array(z.object({ model_id: optionalText, threshold: optionalNumber }))),
  /** 重播哪幾份 LLM 審查；沒有重播時沒有這一段。 */
  llm_reviews: lenient(z.array(z.object({ review_set_id: z.string() }))),
  execution: lenient(
    z.object({
      timeframe: optionalText,
      entry_order: optionalText,
      fill_rule: optionalText,
      maker_fee_pct: optionalNumber,
      taker_fee_pct: optionalNumber,
      slippage_pct: optionalNumber,
      spread_pct: optionalNumber,
      max_holding_bars: optionalNumber,
      apply_funding: optionalFlag,
    }),
  ),
  account: lenient(
    z.object({
      initial_equity: optionalNumber,
      leverage: optionalNumber,
      sizing: lenient(
        z.object({ method: optionalText, risk_pct: optionalNumber, risk_amount: optionalNumber }),
      ),
    }),
  ),
  risk: lenient(
    z.object({
      max_leverage: optionalNumber,
      max_daily_loss_pct: optionalNumber,
      max_drawdown_pct: optionalNumber,
      max_open_positions: optionalNumber,
      max_total_exposure_pct: optionalNumber,
      max_consecutive_losses: optionalNumber,
      consecutive_loss_cooldown_hours: optionalNumber,
      max_correlated_risk_pct: optionalNumber,
    }),
  ),
});

const sourceSeriesSchema = z.object({
  bars: optionalNumber,
  missing_bars: optionalNumber,
  first_bar_time: optionalText,
  last_bar_time: optionalText,
  checksum: optionalText,
});

const sourceSymbolSchema = z.object({
  /** 時間框架 → 那一段 K 線。 */
  series: lenient(z.record(z.string(), sourceSeriesSchema)),
  funding_rates: lenient(
    z.object({ count: optionalNumber, first_time: optionalText, last_time: optionalText }),
  ),
});

/** 這次回測實際讀了哪些市場資料。 */
export const backtestSourceDataSchema = z.object({
  start: optionalText,
  end: optionalText,
  warmup_start: optionalText,
  execution_timeframe: optionalText,
  /** 標的 → 它的 K 線與資金費率。 */
  symbols: lenient(z.record(z.string(), sourceSymbolSchema)),
});

export const backtestDetailSchema = backtestJobSchema.extend({
  results: z.array(backtestResultSchema),
  spec: backtestSpecSchema,
  /** 還沒有讀資料（等待中、一開始就失敗）時是 null。 */
  source_data: lenient(backtestSourceDataSchema),
  /** 市場資料的檢查碼：同一份設定加上同一批資料，結果相同。 */
  source_data_version: z.string().nullable(),
  /** 資料上的提醒（資金費率不完整、K 線有缺漏…）。 */
  warnings: z.array(z.string()),
});

/** 一筆交易：一個 Setup 從進場成交到最後一次出場。 */
export const backtestTradeSchema = z.object({
  /** 這個策略裡的第幾筆（依出場先後，從 1 開始）。 */
  sequence: z.number().int(),
  setup_id: z.string(),
  symbol: z.string(),
  definition: z.string(),
  model: z.string(),
  timeframe: z.string(),
  direction: z.string(),
  detected_at: z.string(),
  entry_time: z.string(),
  exit_time: z.string(),
  entry_price: z.number(),
  exit_price: z.number(),
  contracts: z.number(),
  notional: z.number(),
  stop_loss: z.number(),
  take_profit: z.number(),
  initial_risk: z.number(),
  /** 只看價格的損益，沒有扣成本。 */
  gross_pnl: z.number(),
  fees: z.number(),
  slippage_cost: z.number(),
  funding: z.number(),
  net_pnl: z.number(),
  r_gross: z.number(),
  r_net: z.number(),
  exit_reason: z.string(),
  sessions: z.array(z.string()),
  trend: z.string().nullable(),
  volatility: z.string().nullable(),
  /** 模型名稱 → 進場當下的分數；算不出來時是 null。 */
  scores: z.record(z.string(), z.number().nullable()),
  notes: z.array(z.string()),
});

/** 一次成交（進場、分批停利、停損…）。 */
export const tradeFillSchema = z.object({
  kind: z.string(),
  time: z.string(),
  price: z.number(),
  /** 沒有滑價時的價格。 */
  reference_price: optionalNumber,
  contracts: z.number(),
  fee: z.number(),
  is_taker: z.boolean(),
  note: optionalText,
});

/** 進場當下的 Setup：交易計畫與成立的依據。 */
export const tradeSetupSchema = z.object({
  status: optionalText,
  htf_bias: optionalText,
  setup_type: optionalText,
  definition_version: optionalText,
  expires_at: optionalText,
  entry_price: optionalNumber,
  stop_loss: optionalNumber,
  take_profit: optionalNumber,
  risk_reward: optionalNumber,
  reference_price: optionalNumber,
  entry_zone: lenient(rangeSchema),
  /** 條件名稱 → 成立與否。 */
  conditions: lenient(z.record(z.string(), z.boolean())),
  optional_met: optionalTexts,
  hit_exclusions: optionalTexts,
  failed_required: optionalTexts,
  /** 成立的依據（各模型不同），原樣顯示。 */
  evidence: lenient(z.record(z.string(), z.unknown())),
});

export const backtestTradeDetailSchema = backtestTradeSchema.extend({
  setup: lenient(tradeSetupSchema),
  fills: z.array(tradeFillSchema),
});

/** 交易查詢的 `meta`：符合條件的總筆數與這一頁的位置。 */
export const tradesMetaSchema = z.object({
  total: z.number().int(),
  limit: z.number().int(),
  offset: z.number().int(),
});

/** 權益曲線上的一個點，代表一段時間。 */
export const equityPointSchema = z.object({
  time: z.string(),
  /** 已實現的餘額。 */
  balance: z.number(),
  /** 含未實現損益的權益（那一段最後的值）。 */
  equity: z.number(),
  /** 那一段裡最低的權益。 */
  equity_low: z.number(),
  /** 那一段裡最深的回撤（正數，%）。 */
  drawdown_pct: z.number(),
});

/** 一個分組的績效。 */
export const groupMetricSchema = z.object({
  dimension: z.string(),
  key: z.string(),
  trades: z.number().int(),
  wins: z.number().int(),
  losses: z.number().int(),
  win_rate: z.number().nullable(),
  win_rate_low: z.number().nullable(),
  win_rate_high: z.number().nullable(),
  net_profit: z.number(),
  gross_profit_before_costs: z.number(),
  fees: z.number(),
  slippage: z.number(),
  funding: z.number(),
  profit_factor: z.number().nullable(),
  expectancy: z.number().nullable(),
  average_r: z.number().nullable(),
  average_r_before_costs: z.number().nullable(),
  total_r: z.number(),
  average_win_r: z.number().nullable(),
  average_loss_r: z.number().nullable(),
  average_holding_seconds: z.number().nullable(),
  /** 交易不到 30 筆：統計量的不確定性很大。 */
  is_small_sample: z.boolean(),
});

export const backtestDefinitionOptionSchema = z.object({
  name: z.string(),
  model: z.string(),
  /** Setup 所在的時間框架。 */
  timeframe: z.string(),
  bias_timeframes: z.array(z.string()),
});

/** 表單會顯示的預設值；其他欄位留給後端補。 */
const backtestDefaultsSchema = z.object({
  execution: z.object({
    timeframe: z.string(),
    entry_order: z.string(),
    maker_fee_pct: z.number(),
    taker_fee_pct: z.number(),
    slippage_pct: z.number(),
    spread_pct: z.number(),
  }),
  account: z.object({
    initial_equity: z.number(),
    leverage: z.number(),
    sizing: z.object({ method: z.string(), risk_pct: z.number() }),
  }),
  risk: z.object({
    max_leverage: z.number(),
    /** null 代表不限制。 */
    max_daily_loss_pct: z.number().nullable(),
    max_drawdown_pct: z.number().nullable(),
    max_open_positions: z.number().int().nullable(),
    max_total_exposure_pct: z.number().nullable(),
    max_consecutive_losses: z.number().int().nullable(),
  }),
});

/** 建立回測時可以選的內容、預設值與上限。 */
export const backtestOptionsSchema = z.object({
  backtest_version: z.string(),
  versions: z.record(z.string(), z.string()),
  definitions: z.array(backtestDefinitionOptionSchema),
  execution_timeframes: z.array(z.string()),
  entry_orders: z.array(z.string()),
  fill_rules: z.array(z.string()),
  defaults: backtestDefaultsSchema,
  limits: z.object({
    max_symbols: z.number().int(),
    max_definitions: z.number().int(),
    max_ai_filters: z.number().int(),
  }),
  dimensions: z.array(z.string()),
});

export type BacktestJobStatus = z.infer<typeof backtestJobStatusSchema>;
export type BacktestResultSummary = z.infer<typeof backtestResultSummarySchema>;
export type BacktestJob = z.infer<typeof backtestJobSchema>;
export type TradeStats = z.infer<typeof tradeStatsSchema>;
export type BacktestMetrics = z.infer<typeof backtestMetricsSchema>;
export type BacktestComparison = z.infer<typeof backtestComparisonSchema>;
export type ComparisonSegment = z.infer<typeof comparisonSegmentSchema>;
export type BootstrapInterval = z.infer<typeof bootstrapIntervalSchema>;
export type MetricRatio = z.infer<typeof ratioSchema>;
export type CostBreakdown = z.infer<typeof costBreakdownSchema>;
export type MonthlyReturn = z.infer<typeof monthlyReturnSchema>;
export type BacktestResult = z.infer<typeof backtestResultSchema>;
export type BacktestSpec = z.infer<typeof backtestSpecSchema>;
export type BacktestSourceData = z.infer<typeof backtestSourceDataSchema>;
export type BacktestDetail = z.infer<typeof backtestDetailSchema>;
export type BacktestTrade = z.infer<typeof backtestTradeSchema>;
export type TradeFill = z.infer<typeof tradeFillSchema>;
export type TradeSetup = z.infer<typeof tradeSetupSchema>;
export type BacktestTradeDetail = z.infer<typeof backtestTradeDetailSchema>;
export type TradesMeta = z.infer<typeof tradesMetaSchema>;
export type EquityPoint = z.infer<typeof equityPointSchema>;
export type GroupMetric = z.infer<typeof groupMetricSchema>;
export type BacktestDefinitionOption = z.infer<typeof backtestDefinitionOptionSchema>;
export type BacktestOptions = z.infer<typeof backtestOptionsSchema>;

/** 一頁交易與它的分頁資訊。 */
export interface TradePage {
  data: BacktestTrade[];
  meta: TradesMeta;
}

/** 交易只看獲利的還是虧損的。 */
export type TradeOutcome = "win" | "loss";

/** `GET /api/v1/backtests/{id}/trades` 的查詢條件；沒有指定的條件不篩選。 */
export interface TradeQuery {
  variant: string;
  symbol?: string;
  direction?: string;
  definition?: string;
  exitReason?: string;
  outcome?: TradeOutcome;
  limit: number;
  offset: number;
}

/** 一個 AI 過濾：用哪個模型、分數至少要多少才交易。 */
export interface AiFilterRequest {
  model_id: string;
  threshold: number;
}

/**
 * 策略設定裡由表單決定的部分（回測與模擬交易共用，沒有時間範圍）。其餘的欄位不送，
 * 由後端使用預設值；後端以嚴格模式解析，數值一定要是 JSON 的數字，整數欄位一定要是整數。
 */
export interface StrategySpecRequest {
  exchange: string | undefined;
  symbols: string[];
  /** 內建 Setup 定義的名稱。 */
  definitions: string[];
  execution: {
    timeframe: string;
    entry_order: string;
    maker_fee_pct: number;
    taker_fee_pct: number;
    slippage_pct: number;
    spread_pct: number;
  };
  account: {
    initial_equity: number;
    leverage: number;
    sizing: { method: string; risk_pct: number };
  };
  risk: {
    max_leverage: number;
    /** null 代表不限制。 */
    max_daily_loss_pct: number | null;
    max_drawdown_pct: number | null;
    max_open_positions: number | null;
    max_total_exposure_pct: number | null;
    max_consecutive_losses: number | null;
  };
  ai_filters?: AiFilterRequest[];
}

/** 回測設定裡由表單決定的部分：策略設定加上時間範圍。 */
export interface BacktestSpecRequest extends StrategySpecRequest {
  /** 帶時區的 ISO 8601 時間。 */
  start: string;
  end: string;
}

/** `POST /api/v1/backtests` 的 body。 */
export interface BacktestRequest {
  name: string;
  spec: BacktestSpecRequest;
}
