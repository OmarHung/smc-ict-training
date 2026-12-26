import { z } from "zod";

import {
  backtestMetricsSchema,
  backtestOptionsSchema,
  backtestSourceDataSchema,
  backtestSpecSchema,
  backtestTradeSchema,
  tradeFillSchema,
  tradeSetupSchema,
  type StrategySpecRequest,
} from "./backtest";

/**
 * 模擬交易（Paper Trading）的 API 型別，對應 backend/app/schemas/paper_trading.py。
 *
 * 模擬交易的成交全部是模擬的，系統沒有實盤下單的功能。帳戶的內容是「處理到 `as_of` 那一刻」的樣子，
 * 不是即時報價；所有金額、報酬率與 R 都已扣除交易成本，除非欄位名稱帶 `gross`。
 */

/** 儲存成 JSON 的深層欄位：缺少或是 null 都當成「沒有資料」（null）。 */
function lenient<Schema extends z.ZodType>(schema: Schema) {
  return schema.nullish().transform((value) => value ?? null);
}

const optionalNumber = lenient(z.number());
const optionalText = lenient(z.string());

/**
 * 模擬交易帳戶的狀態。決定輪詢與能不能停止，所以不接受不認得的值：
 * running（排程持續處理）、stopping（已要求停止，下一次處理時平倉）、stopped、failed。
 */
export const paperStatusSchema = z.enum(["running", "stopping", "stopped", "failed"]);

/** 這個帳戶使用的策略版本。 */
export const paperStrategySchema = z.object({
  name: z.string(),
  version: z.number().int(),
  version_id: z.string(),
  /** 策略設定（含各模組版本）的雜湊；相同代表設定完全相同。 */
  fingerprint: z.string(),
  rule_version: z.string(),
  setup_version: z.string(),
  feature_version: z.string(),
  /** 撮合引擎的版本，與回測的 backtest_version 相同。 */
  engine_version: z.string(),
  /** 用來過濾 Setup 的模型；純規則策略是 null。 */
  model_id: z.string().nullable(),
  threshold: z.number().nullable(),
});

/** 清單上的一個模擬交易帳戶。 */
export const paperSessionSchema = z.object({
  id: z.string(),
  name: z.string(),
  /** 固定是 `paper`：系統沒有實盤下單。 */
  mode: z.string(),
  status: paperStatusSchema,
  /** 停止的原因：requested / expired / depleted。 */
  stop_reason: z.string().nullable(),
  exchange: z.string(),
  symbols: z.array(z.string()),
  execution_timeframe: z.string(),
  strategy: paperStrategySchema,
  initial_equity: z.number(),
  /** 已實現的餘額（扣掉所有成本）。 */
  balance: z.number(),
  /** 餘額加上未實現損益。 */
  equity: z.number(),
  total_return_pct: z.number(),
  started_at: z.string(),
  expires_at: z.string(),
  /** 已經處理到哪一刻；還沒處理過任何一根 K 線時是 null。 */
  as_of: z.string().nullable(),
  /** 正在等哪一筆還沒到的市場資料。 */
  waiting_for: z.string().nullable(),
  ticks: z.number().int(),
  last_tick_at: z.string().nullable(),
  last_advanced_at: z.string().nullable(),
  consecutive_failures: z.number().int(),
  /** 最近一次處理遇到的問題；failed 時是不能繼續的原因。 */
  error_message: z.string().nullable(),
  requested_by: z.string(),
  stop_requested_by: z.string().nullable(),
  stop_requested_at: z.string().nullable(),
  created_at: z.string(),
  stopped_at: z.string().nullable(),
});

/** 過濾 Setup 的模型。 */
export const paperModelSchema = z.object({
  id: z.string(),
  name: z.string(),
  version: z.number().int(),
  task: z.string(),
  algorithm: z.string(),
  /** 模型有沒有通過啟用門檻；沒有通過的模型只能當作研究。 */
  passed_gates: z.boolean(),
});

const exposureItemSchema = z.object({
  symbol: optionalText,
  direction: optionalText,
  notional: optionalNumber,
  risk_amount: optionalNumber,
  is_pending: lenient(z.boolean()),
});

const exposureSchema = z.object({
  open_notional: optionalNumber,
  pending_notional: optionalNumber,
  open_risk: optionalNumber,
  pending_risk: optionalNumber,
  exposure_pct: optionalNumber,
  items: lenient(z.array(exposureItemSchema)),
});

const riskStateSchema = z.object({
  peak_equity: optionalNumber,
  drawdown_pct: optionalNumber,
  daily_loss_pct: optionalNumber,
  consecutive_losses: optionalNumber,
  last_loss_at: optionalText,
  halted_at: optionalText,
  daily_loss_locked_on: optionalText,
  /** 目前被哪一項風險限制擋住；沒有時是 null。 */
  blocked_by: optionalText,
  blocked_detail: optionalText,
});

/**
 * 帳戶在 `as_of` 的樣子（backend/app/modules/paper_trading/account.py 的 `account_snapshot`）。
 * 是儲存的 JSON：每個欄位都可能缺少，缺少的當成沒有資料，不當成 0。
 */
export const paperSnapshotSchema = z.object({
  as_of: optionalText,
  initial_equity: optionalNumber,
  balance: optionalNumber,
  equity: optionalNumber,
  unrealized_pnl: optionalNumber,
  realized_pnl: optionalNumber,
  total_pnl: optionalNumber,
  total_return_pct: optionalNumber,
  day: optionalText,
  day_start_equity: optionalNumber,
  daily_pnl: optionalNumber,
  daily_pnl_pct: optionalNumber,
  used_margin: optionalNumber,
  available_margin: optionalNumber,
  open_positions: optionalNumber,
  pending_orders: optionalNumber,
  closed_positions: optionalNumber,
  exposure: lenient(exposureSchema),
  risk: lenient(riskStateSchema),
});

/** 一個模擬交易帳戶的完整內容。 */
export const paperSessionDetailSchema = paperSessionSchema.extend({
  /** 完整的策略設定（含後端補上的預設值與各模組版本）。 */
  spec: backtestSpecSchema,
  model: paperModelSchema.nullable(),
  /** 還沒處理過任何一根 K 線時是 null。 */
  snapshot: lenient(paperSnapshotSchema),
  /** 到 `as_of` 為止的績效報告（欄位與回測相同，已扣除成本）。 */
  performance: lenient(backtestMetricsSchema),
  source_data: lenient(backtestSourceDataSchema),
  /** 對市場資料與模型的提醒。 */
  warnings: z.array(z.string()),
  history_checksum: z.string().nullable(),
});

const positionShape = {
  setup_id: z.string(),
  symbol: z.string(),
  definition: z.string(),
  model: z.string(),
  timeframe: z.string(),
  direction: z.string(),
  detected_at: z.string(),
  entry_time: z.string(),
  entry_price: z.number(),
  initial_contracts: z.number(),
  /** 目前還持有的口數（分批停利之後會變少）。 */
  contracts: z.number(),
  notional: z.number(),
  initial_stop_loss: z.number(),
  /** 目前的停損（保本或移動停損之後會改變）。 */
  stop_loss: z.number(),
  take_profit: z.number(),
  initial_risk: z.number(),
  /** 這個部位到目前為止付的手續費（成交時已經從餘額扣除）。 */
  fees: z.number(),
  /** 資金費率的淨支出：正值是付出，負值是收到（結算時已經反映在餘額上）。 */
  funding: z.number(),
  sessions: z.array(z.string()),
  trend: z.string().nullable(),
  volatility: z.string().nullable(),
  scores: z.record(z.string(), z.number().nullable()),
  notes: z.array(z.string()),
};

/** 還持有的部位。 */
export const paperPositionSchema = z.object({
  ...positionShape,
  /** `as_of` 那一根的收盤價。 */
  mark_price: z.number().nullable(),
  /** 只算價差：（標記價 − 進場價）× 口數 × 合約大小，做空反過來；沒有扣手續費與資金費率。 */
  unrealized_pnl: z.number().nullable(),
  /** 持有到這一刻還沒出場就以收盤價平倉。 */
  holding_deadline: z.string().nullable(),
});

/**
 * 已經出場的交易。欄位包含回測交易的每一個欄位，另外有一開始的口數與停損：
 * 出場之後 `contracts`（還持有的口數）是 0，交易的大小要看 `initial_contracts`。
 * `initial_stop_loss` 與 `stop_loss` 存的都是進場時的停損（引擎沒有保留出場前最後的停損），
 * 所以畫面上只能說「進場時的停損」。
 */
export const paperTradeSchema = backtestTradeSchema.extend({
  initial_contracts: z.number(),
  initial_stop_loss: z.number(),
});

/** 一個 Setup 的訊號：決策引擎決定買進、賣出、等待或拒絕。 */
export const paperSignalSchema = z.object({
  setup_id: z.string(),
  symbol: z.string(),
  definition: z.string(),
  definition_version: z.string(),
  model: z.string(),
  timeframe: z.string(),
  direction: z.string(),
  setup_status: z.string(),
  detected_at: z.string(),
  expires_at: z.string(),
  /** buy / sell（送出進場單）/ wait（帳戶狀態不允許）/ reject。 */
  action: z.string(),
  /** 沒有進場的原因；有進場時是 null。 */
  reason: z.string().nullable(),
  entry_price: z.number(),
  stop_loss: z.number(),
  take_profit: z.number(),
  contracts: z.number().nullable(),
  notional: z.number().nullable(),
  margin: z.number().nullable(),
  risk_amount: z.number().nullable(),
  risk_budget: z.number().nullable(),
  score: z.number().nullable(),
  threshold: z.number().nullable(),
  scored_by: z.string().nullable(),
  sessions: z.array(z.string()),
  trend: z.string().nullable(),
  volatility: z.string().nullable(),
});

/** 決策或風險限制的一項檢查。是儲存的 JSON，欄位可能缺少。 */
export const paperCheckSchema = z.object({
  name: optionalText,
  passed: lenient(z.boolean()),
  detail: optionalText,
  /** 只有風險限制的檢查有：這一項限制管的範圍。 */
  scope: optionalText,
});

/** 一個訊號的完整內容：每一項檢查、Setup 成立當下的依據，以及模型看到的特徵。 */
export const paperSignalDetailSchema = paperSignalSchema.extend({
  checks: z.array(paperCheckSchema),
  risk_checks: z.array(paperCheckSchema),
  setup: lenient(tradeSetupSchema),
  features: lenient(z.record(z.string(), z.unknown())),
});

/** 一筆交易的完整內容：每一次成交，以及進場當下的 Setup 與決策。 */
export const paperTradeDetailSchema = paperTradeSchema.extend({
  fills: z.array(tradeFillSchema),
  signal: paperSignalDetailSchema.nullable(),
});

/** 進場單。 */
export const paperOrderSchema = z.object({
  setup_id: z.string(),
  symbol: z.string(),
  direction: z.string(),
  order_type: z.string(),
  price: z.number(),
  stop_loss: z.number(),
  take_profit: z.number(),
  contracts: z.number(),
  risk_amount: z.number(),
  submitted_at: z.string(),
  /** 到這一刻還沒成交就取消。 */
  deadline: z.string(),
  status: z.string(),
  closed_at: z.string().nullable(),
});

/** 讓餘額改變的一筆明細：成交或資金費率結算。 */
export const paperTransactionSchema = z.object({
  sequence: z.number().int(),
  time: z.string(),
  kind: z.string(),
  setup_id: z.string(),
  symbol: z.string(),
  contracts: z.number().nullable(),
  price: z.number().nullable(),
  reference_price: z.number().nullable(),
  is_taker: z.boolean().nullable(),
  fee: z.number(),
  /** 資金費率（只有資金費率結算有）。 */
  rate: z.number().nullable(),
  /** 這一筆讓餘額增加多少（負數是減少）。 */
  amount: z.number(),
  note: z.string().nullable(),
});

/** `GET /paper-trading/performance`。 */
export const paperPerformanceSchema = z.object({
  session_id: z.string(),
  status: paperStatusSchema,
  as_of: z.string().nullable(),
  /** 績效是否已扣除交易成本。 */
  costs_included: z.boolean(),
  /** 已經出場的交易不到 30 筆：統計量不能當作策略有效或無效的證據。 */
  is_small_sample: z.boolean(),
  snapshot: lenient(paperSnapshotSchema),
  /**
   * 還沒處理過任何一根 K 線時是 null。`final_equity`、`net_profit`、`total_return_pct`
   * 包含還持有的部位的未實現損益（與帳戶總覽的權益、總損益、報酬率相同）；
   * 勝率、獲利因子、平均 R、成本拆分等交易統計只算已經出場的交易。
   */
  metrics: lenient(backtestMetricsSchema),
  warnings: z.array(z.string()),
});

/** `GET /paper-trading/options`：開始模擬交易時可以選的內容、預設值與上限。 */
export const paperOptionsSchema = z.object({
  /** 策略設定可以選的內容與預設值（與回測相同，但不含時間範圍）。 */
  strategy: backtestOptionsSchema,
  limits: z.object({
    max_running_sessions: z.number().int(),
    default_session_days: z.number().int(),
    max_session_days: z.number().int(),
    max_ai_filters: z.number().int(),
  }),
  /** 排程每隔幾秒處理一次。 */
  tick_interval_seconds: z.number(),
  /** 固定是 false：系統沒有任何實盤下單的程式碼。 */
  live_trading_enabled: z.boolean(),
});

/** 開始與停止的 `meta`：有沒有成功通知背景工作立刻處理。 */
export const paperCommandMetaSchema = z.object({
  dispatched: z.boolean(),
});

export type PaperStatus = z.infer<typeof paperStatusSchema>;
export type PaperStrategy = z.infer<typeof paperStrategySchema>;
export type PaperSession = z.infer<typeof paperSessionSchema>;
export type PaperModel = z.infer<typeof paperModelSchema>;
export type PaperSnapshot = z.infer<typeof paperSnapshotSchema>;
export type PaperExposure = NonNullable<PaperSnapshot["exposure"]>;
export type PaperRiskState = NonNullable<PaperSnapshot["risk"]>;
export type PaperSessionDetail = z.infer<typeof paperSessionDetailSchema>;
export type PaperPosition = z.infer<typeof paperPositionSchema>;
export type PaperTrade = z.infer<typeof paperTradeSchema>;
export type PaperSignal = z.infer<typeof paperSignalSchema>;
export type PaperCheck = z.infer<typeof paperCheckSchema>;
export type PaperSignalDetail = z.infer<typeof paperSignalDetailSchema>;
export type PaperTradeDetail = z.infer<typeof paperTradeDetailSchema>;
export type PaperOrder = z.infer<typeof paperOrderSchema>;
export type PaperTransaction = z.infer<typeof paperTransactionSchema>;
export type PaperPerformance = z.infer<typeof paperPerformanceSchema>;
export type PaperOptions = z.infer<typeof paperOptionsSchema>;
export type PaperCommandMeta = z.infer<typeof paperCommandMetaSchema>;

/** 一頁的位置：每頁幾筆、從第幾筆開始。 */
export interface PaperPageQuery {
  limit: number;
  offset: number;
}

/** 訊號清單的查詢：可以只看某一種決定。 */
export interface PaperSignalQuery extends PaperPageQuery {
  action?: string;
}

/** `POST /api/v1/paper-trading/start` 的 body。 */
export interface PaperStartRequest {
  name: string;
  /** 策略設定：與回測設定相同，但不含 `start` 與 `end`。 */
  spec: StrategySpecRequest;
  /** 最多進行幾天，到期自動停止；省略時使用後端的預設值。 */
  max_days?: number;
}
