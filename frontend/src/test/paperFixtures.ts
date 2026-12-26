import { z } from "zod";

import {
  paperOptionsSchema,
  paperOrderSchema,
  paperPerformanceSchema,
  paperPositionSchema,
  paperSessionDetailSchema,
  paperSessionSchema,
  paperSignalDetailSchema,
  paperSignalSchema,
  paperTradeDetailSchema,
  paperTradeSchema,
  paperTransactionSchema,
  type PaperSession,
  type PaperSessionDetail,
} from "@/types/paperTrading";

import {
  EQUITY_POINTS,
  RAW_EQUITY,
  RAW_OPTIONS,
  RAW_RULE_DETAIL,
  RAW_TRADE_DETAIL,
  RAW_TRADES_PAGE,
} from "./backtestFixtures";
import type { StubResponse } from "./stubBackend";

/**
 * 模擬交易功能的測試專用資料。交易、成交、Setup、績效報告、資料來源與權益曲線沿用回測的樣本
 * （模擬交易與回測用同一個撮合引擎，欄位相同）；帳戶、部位、訊號、進場單與交易明細是依
 * backend/app/schemas/paper_trading.py 的欄位手寫的。
 * 只能被 *.test.ts(x) 匯入；畫面上的資料一律來自後端 API，不會顯示這裡的任何數字。
 *
 * `RAW_*` 是後端回應的樣子（給 `stubBackend` 用，讓元件走真正的解析）；
 * 其他的常數是通過 schema 之後的樣子（直接傳給元件與純函式）。
 */

const PAPER_PATH = "/api/v1/paper-trading";

export const PAPER_PATHS = {
  options: `${PAPER_PATH}/options`,
  sessions: `${PAPER_PATH}/sessions?limit=50`,
  start: `${PAPER_PATH}/start`,
  stop: `${PAPER_PATH}/stop`,
} as const;

export const RUNNING_ID = "7b1c8f0e-3f0a-4c55-9a53-0d6f6a4f2c11";
export const STOPPED_ID = "2e4f7a90-51c2-4a2e-8f0b-6f3b9f0c7d22";
export const FAILED_ID = "9a3d5c71-8e24-4b19-b6d7-1c2e3f4a5b33";
export const NEW_ID = "c4e2a6b8-0d1f-4e3a-9b7c-5d6e7f8a9b44";

export function paperSessionPath(sessionId: string): string {
  return `${PAPER_PATH}/sessions/${sessionId}`;
}

/** 帳戶底下某一類資料的路徑；`query` 是 `session_id` 後面的條件（例如 `limit=25&offset=0`）。 */
export function paperLedgerPath(resource: string, sessionId = RUNNING_ID, query = ""): string {
  const suffix = query === "" ? "" : `&${query}`;
  return `${PAPER_PATH}/${resource}?session_id=${sessionId}${suffix}`;
}

/** 第一頁的查詢條件（每頁 25 筆）。 */
export const FIRST_PAGE = "limit=25&offset=0";

export const RAW_PAPER_OPTIONS = {
  strategy: RAW_OPTIONS,
  limits: {
    max_running_sessions: 3,
    default_session_days: 30,
    max_session_days: 365,
    max_ai_filters: 1,
  },
  tick_interval_seconds: 60,
  live_trading_enabled: false,
};

export const PAPER_OPTIONS = paperOptionsSchema.parse(RAW_PAPER_OPTIONS);

const STRATEGY = {
  name: "paper-silver-bullet",
  version: 2,
  version_id: "0f6d2b1a-7c3e-4d5f-8a9b-1c2d3e4f5a66",
  fingerprint: "5f2c9d1e8b7a6c5d4e3f2a1b0c9d8e7f6a5b4c3d2e1f0a9b8c7d6e5f4a3b2c1d",
  rule_version: "1.4.0",
  setup_version: "1.2.0",
  feature_version: "1.1.0",
  engine_version: "1.1.0",
  model_id: null,
  threshold: null,
};

/** 進行中的帳戶：已經處理到 05:00，正在等下一根 K 線。 */
export const RUNNING_SESSION: PaperSession = paperSessionSchema.parse({
  id: RUNNING_ID,
  name: "paper-silver-bullet",
  mode: "paper",
  status: "running",
  stop_reason: null,
  exchange: "okx",
  symbols: ["BTC-USDT-SWAP", "ETH-USDT-SWAP"],
  execution_timeframe: "5m",
  strategy: STRATEGY,
  initial_equity: 10000,
  balance: 10120.5,
  equity: 10168.25,
  total_return_pct: 1.6825,
  started_at: "2026-12-20T00:00:00Z",
  expires_at: "2027-01-19T00:00:00Z",
  as_of: "2026-12-26T05:00:00Z",
  waiting_for: "等待 BTC-USDT-SWAP 5m 在 2026-12-26T05:05:00+00:00 收盤的 K 線",
  ticks: 8640,
  last_tick_at: "2026-12-26T05:04:30Z",
  last_advanced_at: "2026-12-26T05:00:20Z",
  consecutive_failures: 0,
  error_message: null,
  requested_by: "admin",
  stop_requested_by: null,
  stop_requested_at: null,
  created_at: "2026-12-19T23:58:00Z",
  stopped_at: null,
});

/** 剛開始、還沒處理過任何一根 K 線的帳戶。 */
export const NEW_SESSION: PaperSession = {
  ...RUNNING_SESSION,
  id: NEW_ID,
  name: "paper-new",
  balance: 10000,
  equity: 10000,
  total_return_pct: 0,
  started_at: "2026-12-26T05:10:00Z",
  as_of: null,
  waiting_for: null,
  ticks: 0,
  last_tick_at: null,
  last_advanced_at: null,
  created_at: "2026-12-26T05:07:00Z",
};

/** 使用者已經要求停止、還沒有平倉的帳戶。 */
export const STOPPING_SESSION: PaperSession = {
  ...RUNNING_SESSION,
  status: "stopping",
  stop_requested_by: "admin",
  stop_requested_at: "2026-12-26T05:06:00Z",
};

/** 使用者停止的帳戶。 */
export const STOPPED_SESSION: PaperSession = {
  ...RUNNING_SESSION,
  id: STOPPED_ID,
  name: "paper-stopped",
  status: "stopped",
  stop_reason: "requested",
  balance: 9871.4,
  equity: 9871.4,
  total_return_pct: -1.286,
  started_at: "2026-12-01T00:00:00Z",
  as_of: "2026-12-10T08:00:00Z",
  waiting_for: null,
  last_tick_at: "2026-12-10T08:00:40Z",
  last_advanced_at: "2026-12-10T08:00:40Z",
  stop_requested_by: "admin",
  stop_requested_at: "2026-12-10T07:58:00Z",
  created_at: "2026-11-30T23:50:00Z",
  stopped_at: "2026-12-10T08:00:40Z",
};

export const FAILED_MESSAGE =
  "重算的結果與已經記錄的歷史不一致（第 12 筆交易明細不同），不能繼續：已經記錄的內容保持原樣。";

/** 不能繼續的帳戶。 */
export const FAILED_SESSION: PaperSession = {
  ...STOPPED_SESSION,
  id: FAILED_ID,
  name: "paper-failed",
  status: "failed",
  stop_reason: null,
  consecutive_failures: 1,
  error_message: FAILED_MESSAGE,
  stop_requested_by: null,
  stop_requested_at: null,
};

export const PAPER_SESSIONS: PaperSession[] = [RUNNING_SESSION, STOPPED_SESSION, FAILED_SESSION];

export const RAW_SNAPSHOT = {
  as_of: "2026-12-26T05:00:00+00:00",
  initial_equity: 10000,
  balance: 10120.5,
  equity: 10168.25,
  unrealized_pnl: 47.75,
  realized_pnl: 120.5,
  total_pnl: 168.25,
  total_return_pct: 1.6825,
  day: "2026-12-26",
  day_start_equity: 10150,
  daily_pnl: 18.25,
  daily_pnl_pct: 0.1798,
  used_margin: 2043.52,
  available_margin: 8124.73,
  open_positions: 1,
  pending_orders: 1,
  closed_positions: 3,
  exposure: {
    open_notional: 6130.55,
    pending_notional: 3020.1,
    open_risk: 80.75,
    pending_risk: 40.2,
    exposure_pct: 60.29,
    items: [
      {
        symbol: "ETH-USDT-SWAP",
        direction: "long",
        notional: 6130.55,
        risk_amount: 80.75,
        is_pending: false,
      },
      {
        symbol: "BTC-USDT-SWAP",
        direction: "short",
        notional: 3020.1,
        risk_amount: 40.2,
        is_pending: true,
      },
    ],
  },
  risk: {
    peak_equity: 10200,
    drawdown_pct: 0.3113,
    daily_loss_pct: 0,
    consecutive_losses: 1,
    last_loss_at: "2026-12-25T14:35:00+00:00",
    halted_at: null,
    daily_loss_locked_on: null,
    blocked_by: null,
    blocked_detail: null,
  },
};

/** 被風險限制擋住時的風險狀態。 */
export const RAW_BLOCKED_RISK = {
  ...RAW_SNAPSHOT.risk,
  daily_loss_pct: 3.2,
  daily_loss_locked_on: "2026-12-26",
  blocked_by: "max_daily_loss",
  blocked_detail: "當日虧損 3.20% 已達上限 3.00%，今天不再開新部位",
};

export const RAW_METRICS = RAW_RULE_DETAIL.results[0].metrics;

export const DATA_WARNING = "資金費率的資料不完整：BTC-USDT-SWAP 的資金費率從 2026-09-22T16:00:00+00:00 才有。";

export const RAW_RUNNING_DETAIL = {
  ...RUNNING_SESSION,
  spec: RAW_RULE_DETAIL.spec,
  model: null,
  snapshot: RAW_SNAPSHOT,
  performance: RAW_METRICS,
  source_data: RAW_RULE_DETAIL.source_data,
  warnings: [DATA_WARNING],
  history_checksum: "c0ffee5e8b7a6c5d4e3f2a1b0c9d8e7f6a5b4c3d2e1f0a9b8c7d6e5f4a3b2c1d",
};

export const RUNNING_DETAIL: PaperSessionDetail = paperSessionDetailSchema.parse(RAW_RUNNING_DETAIL);

/** 剛開始的帳戶：沒有快照、沒有績效。 */
export const RAW_NEW_DETAIL = {
  ...RAW_RUNNING_DETAIL,
  ...NEW_SESSION,
  snapshot: null,
  performance: null,
  source_data: null,
  warnings: [],
  history_checksum: null,
};

export const NEW_DETAIL: PaperSessionDetail = paperSessionDetailSchema.parse(RAW_NEW_DETAIL);

export const STOPPING_DETAIL: PaperSessionDetail = { ...RUNNING_DETAIL, ...STOPPING_SESSION };
export const RAW_STOPPED_DETAIL = { ...RAW_RUNNING_DETAIL, ...STOPPED_SESSION };
export const STOPPED_DETAIL: PaperSessionDetail = paperSessionDetailSchema.parse(RAW_STOPPED_DETAIL);
export const RAW_FAILED_DETAIL = { ...RAW_RUNNING_DETAIL, ...FAILED_SESSION };
export const FAILED_DETAIL: PaperSessionDetail = paperSessionDetailSchema.parse(RAW_FAILED_DETAIL);

export const MODEL_ID = "90bf1bc3-2143-46e9-bb62-593908f5b35a";

/** 使用模型過濾、而且模型沒有通過啟用門檻的帳戶。 */
export const UNGATED_MODEL_DETAIL: PaperSessionDetail = {
  ...RUNNING_DETAIL,
  strategy: { ...RUNNING_DETAIL.strategy, model_id: MODEL_ID, threshold: 0.55 },
  model: {
    id: MODEL_ID,
    name: "win-lgbm",
    version: 3,
    task: "classification",
    algorithm: "lightgbm",
    passed_gates: false,
  },
};

/** 模擬交易的交易：出場之後還持有的口數是 0，大小在 `initial_contracts`。 */
function toPaperTrade<Trade extends { contracts: number; stop_loss: number }>(trade: Trade) {
  return {
    ...trade,
    contracts: 0,
    initial_contracts: trade.contracts,
    initial_stop_loss: trade.stop_loss,
  };
}

/**
 * 已經出場的交易。這份樣本沿用回測樣本的順序（第 1 筆在前）；後端實際回傳的是最新出場的在最前面。
 * 前端不排序，照後端給的順序顯示，所以順序不影響其他測試。
 */
export const RAW_PAPER_TRADES = RAW_TRADES_PAGE.data.map(toPaperTrade);
export const PAPER_TRADES = z.array(paperTradeSchema).parse(RAW_PAPER_TRADES);
export const PAPER_TRADES_META = { total: RAW_PAPER_TRADES.length, limit: 25, offset: 0 };

const { setup: RAW_SETUP, fills: RAW_FILLS, ...RAW_DETAIL_TRADE } = RAW_TRADE_DETAIL;

export const RAW_BUY_SIGNAL = {
  setup_id: RAW_DETAIL_TRADE.setup_id,
  symbol: RAW_DETAIL_TRADE.symbol,
  definition: RAW_DETAIL_TRADE.definition,
  definition_version: "1.2.0",
  model: RAW_DETAIL_TRADE.model,
  timeframe: RAW_DETAIL_TRADE.timeframe,
  direction: RAW_DETAIL_TRADE.direction,
  setup_status: "valid",
  detected_at: RAW_DETAIL_TRADE.detected_at,
  expires_at: "2026-01-15T20:00:00Z",
  action: "buy",
  reason: null,
  entry_price: RAW_DETAIL_TRADE.entry_price,
  stop_loss: RAW_DETAIL_TRADE.stop_loss,
  take_profit: RAW_DETAIL_TRADE.take_profit,
  contracts: RAW_DETAIL_TRADE.contracts,
  notional: RAW_DETAIL_TRADE.notional,
  margin: 6811.72,
  risk_amount: 88.95,
  risk_budget: 100,
  score: null,
  threshold: null,
  scored_by: null,
  sessions: RAW_DETAIL_TRADE.sessions,
  trend: RAW_DETAIL_TRADE.trend,
  volatility: RAW_DETAIL_TRADE.volatility,
};

/** 風險限制擋下來、沒有進場的訊號。 */
export const RAW_WAIT_SIGNAL = {
  ...RAW_BUY_SIGNAL,
  setup_id: "9c1e2d3f4a5b6c7d8e9f0a1b",
  symbol: "BTC-USDT-SWAP",
  direction: "short",
  detected_at: "2026-12-26T03:10:00Z",
  expires_at: "2026-12-26T04:00:00Z",
  action: "wait",
  reason: "risk_limits:max_open_positions",
  contracts: null,
  notional: null,
  margin: null,
  risk_amount: null,
  risk_budget: null,
};

/** 模型分數沒有達到門檻、被拒絕的訊號。 */
export const RAW_REJECT_SIGNAL = {
  ...RAW_WAIT_SIGNAL,
  setup_id: "1a2b3c4d5e6f7a8b9c0d1e2f",
  detected_at: "2026-12-26T02:20:00Z",
  action: "reject",
  reason: "model_filter",
  score: 0.4312,
  threshold: 0.55,
  scored_by: "win-lgbm",
};

export const RAW_SIGNALS = [RAW_WAIT_SIGNAL, RAW_REJECT_SIGNAL, RAW_BUY_SIGNAL];
export const PAPER_SIGNALS = z.array(paperSignalSchema).parse(RAW_SIGNALS);
export const SIGNALS_META = { total: RAW_SIGNALS.length, limit: 25, offset: 0 };

export const RAW_SIGNAL_DETAIL = {
  ...RAW_BUY_SIGNAL,
  checks: [
    { name: "setup_rules", passed: true, detail: "規則引擎判定 Setup 成立" },
    { name: "risk_reward", passed: true, detail: "風險報酬比 2.00 ≥ 1.50" },
  ],
  risk_checks: [
    { name: "max_open_positions", passed: true, detail: "持有 0 個部位，上限 3", scope: "account" },
  ],
  setup: RAW_SETUP,
  features: { atr_pct: 0.3027, htf_bias: "bullish", session_ny_pm: true, missing_feature: null },
};

export const SIGNAL_DETAIL = paperSignalDetailSchema.parse(RAW_SIGNAL_DETAIL);

/** 被風險限制擋下來的訊號的明細：哪一項沒過看得出來。 */
export const RAW_WAIT_SIGNAL_DETAIL = {
  ...RAW_WAIT_SIGNAL,
  checks: [{ name: "setup_rules", passed: true, detail: "規則引擎判定 Setup 成立" }],
  risk_checks: [
    { name: "max_open_positions", passed: false, detail: "持有 3 個部位，上限 3", scope: "account" },
  ],
  setup: { ...RAW_SETUP, status: "valid" },
  features: null,
};

export const RAW_PAPER_TRADE_DETAIL = {
  ...toPaperTrade(RAW_DETAIL_TRADE),
  fills: RAW_FILLS,
  signal: RAW_SIGNAL_DETAIL,
};

export const PAPER_TRADE_DETAIL = paperTradeDetailSchema.parse(RAW_PAPER_TRADE_DETAIL);

export const RAW_POSITION = {
  setup_id: "3f4e5d6c7b8a9f0e1d2c3b4a",
  symbol: "ETH-USDT-SWAP",
  definition: "silver_bullet_5m",
  model: "silver_bullet",
  timeframe: "5m",
  direction: "long",
  detected_at: "2026-12-26T03:40:00Z",
  entry_time: "2026-12-26T03:45:00Z",
  entry_price: 3301.2,
  initial_contracts: 3.2,
  contracts: 1.6,
  notional: 5281.92,
  initial_stop_loss: 3276,
  stop_loss: 3301.2,
  take_profit: 3351.6,
  initial_risk: 80.64,
  fees: 2.11,
  funding: -0.42,
  sessions: ["ny_pm"],
  trend: "bull_trend",
  volatility: null,
  scores: {},
  notes: ["第一個目標成交之後停損移到進場價"],
  mark_price: 3331.05,
  unrealized_pnl: 47.75,
  holding_deadline: "2026-12-27T03:45:00Z",
};

export const PAPER_POSITIONS = z.array(paperPositionSchema).parse([RAW_POSITION]);

export const RAW_PENDING_ORDER = {
  setup_id: "9c1e2d3f4a5b6c7d8e9f0a1c",
  symbol: "BTC-USDT-SWAP",
  direction: "short",
  order_type: "limit",
  price: 98450.5,
  stop_loss: 98950,
  take_profit: 97450,
  contracts: 0.03,
  risk_amount: 40.2,
  submitted_at: "2026-12-26T04:50:00Z",
  deadline: "2026-12-26T06:00:00Z",
  status: "pending",
  closed_at: null,
};

export const RAW_ORDERS = [
  RAW_PENDING_ORDER,
  {
    ...RAW_PENDING_ORDER,
    setup_id: "3f4e5d6c7b8a9f0e1d2c3b4a",
    symbol: "ETH-USDT-SWAP",
    direction: "long",
    price: 3301.2,
    stop_loss: 3276,
    take_profit: 3351.6,
    contracts: 3.2,
    risk_amount: 80.64,
    submitted_at: "2026-12-26T03:40:00Z",
    deadline: "2026-12-26T04:40:00Z",
    status: "filled",
    closed_at: "2026-12-26T03:45:00Z",
  },
  {
    ...RAW_PENDING_ORDER,
    setup_id: "5a6b7c8d9e0f1a2b3c4d5e6f",
    submitted_at: "2026-12-10T07:30:00Z",
    deadline: "2026-12-10T08:30:00Z",
    status: "session_end",
    closed_at: "2026-12-10T08:00:00Z",
  },
];

export const PAPER_ORDERS = z.array(paperOrderSchema).parse(RAW_ORDERS);
export const ORDERS_META = { total: RAW_ORDERS.length, limit: 25, offset: 0 };

export const RAW_TRANSACTIONS = [
  {
    sequence: 3,
    time: "2026-12-26T04:00:00Z",
    kind: "funding",
    setup_id: "3f4e5d6c7b8a9f0e1d2c3b4a",
    symbol: "ETH-USDT-SWAP",
    contracts: null,
    price: 3320.4,
    reference_price: null,
    is_taker: null,
    fee: 0,
    rate: -0.00008,
    amount: 0.42,
    note: null,
  },
  {
    sequence: 2,
    time: "2026-12-26T03:55:00Z",
    kind: "partial_target",
    setup_id: "3f4e5d6c7b8a9f0e1d2c3b4a",
    symbol: "ETH-USDT-SWAP",
    contracts: 1.6,
    price: 3326.4,
    reference_price: 3326.4,
    is_taker: false,
    fee: 1.06,
    rate: null,
    amount: 39.26,
    note: "第一個目標",
  },
  {
    sequence: 1,
    time: "2026-12-26T03:45:00Z",
    kind: "entry",
    setup_id: "3f4e5d6c7b8a9f0e1d2c3b4a",
    symbol: "ETH-USDT-SWAP",
    contracts: 3.2,
    price: 3301.2,
    reference_price: 3301.2,
    is_taker: true,
    fee: 1.05,
    rate: null,
    amount: -1.05,
    note: null,
  },
];

export const PAPER_TRANSACTIONS = z.array(paperTransactionSchema).parse(RAW_TRANSACTIONS);
export const TRANSACTIONS_META = { total: RAW_TRANSACTIONS.length, limit: 25, offset: 0 };

export const RAW_PAPER_EQUITY = RAW_EQUITY;
export const PAPER_EQUITY = EQUITY_POINTS;

export const RAW_PERFORMANCE = {
  session_id: RUNNING_ID,
  status: "running",
  as_of: "2026-12-26T05:00:00Z",
  costs_included: true,
  is_small_sample: false,
  snapshot: RAW_SNAPSHOT,
  metrics: RAW_METRICS,
  warnings: [DATA_WARNING],
};

export const PAPER_PERFORMANCE = paperPerformanceSchema.parse(RAW_PERFORMANCE);

/** 交易不到 30 筆的績效報告。 */
export const RAW_SMALL_SAMPLE_PERFORMANCE = {
  ...RAW_PERFORMANCE,
  is_small_sample: true,
  metrics: { ...RAW_METRICS, trades: 3, is_small_sample: true },
};

/** 還沒處理過任何一根 K 線時的績效報告：什麼都還沒有。 */
export const RAW_EMPTY_PERFORMANCE = {
  ...RAW_PERFORMANCE,
  session_id: NEW_ID,
  as_of: null,
  is_small_sample: true,
  snapshot: null,
  metrics: null,
  warnings: [],
};

/** 帶有分頁 `meta` 的回應。 */
export function pageResponse(data: unknown, meta: unknown): StubResponse {
  return { status: 200, body: { success: true, data, error: null, meta } };
}

/** 開始與停止的回應：帳戶，以及有沒有通知背景工作。 */
export function commandResponse(session: PaperSession, status: number, dispatched = true): StubResponse {
  return {
    status,
    body: { success: true, data: session, error: null, meta: { dispatched } },
  };
}

function failure(status: number, code: string, message: string): StubResponse {
  return {
    status,
    body: { success: false, data: null, error: { code, message, details: null }, meta: null },
  };
}

export const PAPER_VALIDATION_RESPONSE = failure(
  422,
  "VALIDATION_ERROR",
  "模擬交易一次只能使用一個模型（收到 2 個）",
);

export const ALREADY_RUNNING_RESPONSE = failure(
  409,
  "PAPER_SESSION_ALREADY_RUNNING",
  "已經有同名的模擬交易在進行：paper-silver-bullet",
);

export const TOO_MANY_SESSIONS_RESPONSE = failure(
  429,
  "TOO_MANY_PAPER_SESSIONS",
  "進行中的模擬交易已達上限（3 個），請先停止其中一個",
);

export const NOT_ACTIVE_RESPONSE = failure(
  409,
  "PAPER_SESSION_NOT_ACTIVE",
  "這個模擬交易已經結束，不能再停止",
);

export const PAPER_NOT_FOUND_RESPONSE = failure(404, "NOT_FOUND", "找不到這個模擬交易");

/** 一個進行中的帳戶在頁面上會讀的所有路徑。 */
export function runningLedgerRoutes(sessionId = RUNNING_ID): Record<string, StubResponse> {
  const ok = (data: unknown): StubResponse => ({
    status: 200,
    body: { success: true, data, error: null, meta: null },
  });
  return {
    [paperLedgerPath("positions", sessionId)]: ok([RAW_POSITION]),
    [paperLedgerPath("trades", sessionId, FIRST_PAGE)]: pageResponse(RAW_PAPER_TRADES, PAPER_TRADES_META),
    [paperLedgerPath("signals", sessionId, FIRST_PAGE)]: pageResponse(RAW_SIGNALS, SIGNALS_META),
    [paperLedgerPath("orders", sessionId, FIRST_PAGE)]: pageResponse(RAW_ORDERS, ORDERS_META),
    [paperLedgerPath("transactions", sessionId, FIRST_PAGE)]: pageResponse(
      RAW_TRANSACTIONS,
      TRANSACTIONS_META,
    ),
    [paperLedgerPath("equity", sessionId)]: ok(RAW_PAPER_EQUITY),
    [paperLedgerPath("performance", sessionId)]: ok({ ...RAW_PERFORMANCE, session_id: sessionId }),
  };
}
