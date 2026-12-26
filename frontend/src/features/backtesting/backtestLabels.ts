import { describeDirection } from "@/lib/setupLabels";
import type { StatusPresentation } from "@/lib/status";

/**
 * 回測功能的代碼對應的名稱。專有名詞保留英文；
 * 沒有對應的代碼（後端之後新增的）直接顯示代碼本身，不猜它的意思。
 */

type Labels = Readonly<Record<string, string>>;

function labelFor(labels: Labels, code: string): string {
  return labels[code] ?? code;
}

/** 回測執行到哪一步（backend/app/services/backtest_run.py）。 */
const STAGE_LABELS: Labels = {
  loading: "讀取資料 Loading",
  detecting: "偵測 Setup Detecting",
  simulating: "撮合交易 Simulating",
  saving: "儲存結果 Saving",
};

const ENTRY_ORDER_LABELS: Labels = {
  limit: "限價單 Limit",
  market: "市價單 Market",
  stop: "觸價單 Stop",
};

/** 每一種進場方式實際怎麼下單（docs/backtesting/BACKTESTING.md 3.1）。 */
const ENTRY_ORDER_PURPOSES: Labels = {
  limit: "在 Setup 的進場價掛限價單",
  market: "下一根 K 線開盤以市價進場",
  stop: "在現價往交易方向一段距離的位置掛觸價單",
};

const FILL_RULE_LABELS: Labels = {
  through: "價格要越過 Through",
  touch: "碰到就算 Touch",
};

const SIZING_METHOD_LABELS: Labels = {
  fixed_fractional: "每筆風險占權益的固定比例",
  fixed_risk: "每筆風險固定金額",
};

/** 出場原因（backend 的 ExitReason）。 */
const EXIT_REASON_LABELS: Labels = {
  stop_loss: "停損 Stop loss",
  break_even_stop: "保本停損 Break-even stop",
  trailing_stop: "移動停損 Trailing stop",
  take_profit: "停利 Take profit",
  partial_target: "分批停利 Partial target",
  time_limit: "持有到期 Time limit",
  end_of_backtest: "回測結束 End of backtest",
};

/** 交易可以依哪些出場原因篩選；順序是畫面上選單的順序。 */
export const EXIT_REASONS: readonly string[] = Object.keys(EXIT_REASON_LABELS);

/** 一次成交的種類：進場，或某一種出場。 */
const FILL_KIND_LABELS: Labels = { entry: "進場 Entry", ...EXIT_REASON_LABELS };

/** 進場單最後的結果（backend 的 OrderOutcome）。 */
const ORDER_OUTCOME_LABELS: Labels = {
  filled: "成交",
  partially_filled: "部分成交",
  expired: "到期沒有成交",
  target_before_entry: "成交前價格先到停利",
  stop_before_entry: "成交前價格先到停損",
  price_moved: "成交時價格已經偏離，不成交",
  invalidated: "Setup 失效",
  insufficient_margin: "保證金不足",
  risk_limit: "風險限制成立，掛單取消",
  end_of_backtest: "回測結束時還沒有成交",
};

/** 決策引擎的動作（backend 的 DecisionAction）。 */
const DECISION_ACTION_LABELS: Labels = {
  buy: "買進 Buy",
  sell: "賣出 Sell",
  wait: "等待 Wait",
  reject: "拒絕 Reject",
};

/** 沒有下單的原因：決策引擎的哪一項檢查沒過，以及是哪一條風險限制。 */
const DECISION_REASON_LABELS: Labels = {
  setup_rules: "規則引擎不認為 Setup 成立",
  market_conditions: "不符合方向 / 時段 / 市場狀態的篩選",
  risk_reward: "風險報酬比不足",
  stop_loss: "停損距離不合規定",
  model_filter: "模型分數沒有達到門檻",
  position_size: "算不出可以下單的部位大小",
  risk_limits: "風險限制",
  max_leverage: "槓桿超過上限",
  max_daily_loss: "當日虧損達到上限",
  max_drawdown: "回撤達到上限",
  max_open_positions: "同時持有的部位達到上限",
  max_total_exposure: "總曝險達到上限",
  symbol_exposure: "同一個標的已經有部位或掛單",
  consecutive_losses: "連續虧損後的冷卻期",
  correlated_risk: "相關商品同方向的風險達到上限",
};

/** 分組績效的維度（`GET /backtests/options` 的 `dimensions`）。 */
const DIMENSION_LABELS: Labels = {
  overall: "整體 Overall",
  direction: "方向 Direction",
  symbol: "標的 Symbol",
  definition: "Setup 定義 Definition",
  session: "交易時段 Session",
  trend: "趨勢 Trend",
  volatility: "波動 Volatility",
  month: "月份 Month",
  exit_reason: "出場原因 Exit reason",
};

const TREND_LABELS: Labels = {
  bull_trend: "多頭趨勢 Bull",
  bear_trend: "空頭趨勢 Bear",
  sideway: "盤整 Sideway",
  unknown: "未知",
};

const VOLATILITY_LABELS: Labels = {
  high_volatility: "高波動 High",
  normal_volatility: "一般波動 Normal",
  low_volatility: "低波動 Low",
  unknown: "未知",
};

/** 交易時段的代碼大多是專有名詞，只翻譯兩個特殊的值。 */
const SESSION_LABELS: Labels = {
  none: "不在任何時段",
  unknown: "未知",
};

const OVERALL_KEY_LABELS: Labels = { all: "全部交易" };

/** 每個維度底下各組的名稱怎麼翻譯；沒有列出的維度（標的、定義、月份）直接顯示代碼。 */
const GROUP_KEY_LABELS: Readonly<Record<string, (key: string) => string>> = {
  overall: (key) => labelFor(OVERALL_KEY_LABELS, key),
  direction: describeDirection,
  session: (key) => labelFor(SESSION_LABELS, key),
  trend: (key) => labelFor(TREND_LABELS, key),
  volatility: (key) => labelFor(VOLATILITY_LABELS, key),
  exit_reason: (key) => labelFor(EXIT_REASON_LABELS, key),
};

export function describeBacktestStage(code: string): string {
  return labelFor(STAGE_LABELS, code);
}

export function describeEntryOrder(code: string): string {
  return labelFor(ENTRY_ORDER_LABELS, code);
}

/** 這種進場方式實際怎麼下單；不認得的方式沒有說明。 */
export function describeEntryOrderPurpose(code: string): string | null {
  return ENTRY_ORDER_PURPOSES[code] ?? null;
}

export function describeFillRule(code: string): string {
  return labelFor(FILL_RULE_LABELS, code);
}

export function describeSizingMethod(code: string): string {
  return labelFor(SIZING_METHOD_LABELS, code);
}

export function describeExitReason(code: string): string {
  return labelFor(EXIT_REASON_LABELS, code);
}

export function describeFillKind(code: string): string {
  return labelFor(FILL_KIND_LABELS, code);
}

export function describeOrderOutcome(code: string): string {
  return labelFor(ORDER_OUTCOME_LABELS, code);
}

export function describeTrend(code: string): string {
  return labelFor(TREND_LABELS, code);
}

export function describeVolatility(code: string): string {
  return labelFor(VOLATILITY_LABELS, code);
}

export function describeSession(code: string): string {
  return labelFor(SESSION_LABELS, code);
}

export function describeDimension(code: string): string {
  return labelFor(DIMENSION_LABELS, code);
}

/** 分組績效裡一組的名稱，依它所屬的維度翻譯。 */
export function describeGroupKey(dimension: string, key: string): string {
  return GROUP_KEY_LABELS[dimension]?.(key) ?? key;
}

/** 決策引擎的一項檢查、或一條風險限制的名稱（沒有下單的原因）。 */
export function describeDecisionReason(code: string): string {
  return labelFor(DECISION_REASON_LABELS, code);
}

/**
 * 決策結果的名稱。後端的代碼是「動作」或「動作:原因:細項」（例如 `wait:risk_limits:correlated_risk`）：
 * 動作與每一段原因各自翻譯，用冒號接起來。
 */
export function describeDecision(code: string): string {
  const [action = "", ...reasons] = code.split(":");
  const actionLabel = labelFor(DECISION_ACTION_LABELS, action);
  if (reasons.length === 0) {
    return actionLabel;
  }
  const reasonLabels = reasons.map((reason) => labelFor(DECISION_REASON_LABELS, reason));
  return `${actionLabel}：${reasonLabels.join("：")}`;
}

/**
 * 與基準比較的結論。只有後端判定「樣本外有改善」才用綠色；看不出差別是琥珀色，
 * 資料不足不下結論、用不帶評價的顏色。不認得的結論照樣顯示代碼，不當成好消息。
 */
const VERDICT_PRESENTATION: Readonly<Record<string, StatusPresentation>> = {
  improved: { label: "樣本外有改善", tone: "positive" },
  worse: { label: "樣本外變差", tone: "negative" },
  inconclusive: { label: "看不出差別", tone: "warning" },
  insufficient_data: { label: "資料不足，不下結論", tone: "muted" },
};

/** 整段回測包含樣本內的交易時，後端不對它下結論（`comparison.all.verdict` 是 null）。 */
export const NO_OVERALL_VERDICT: StatusPresentation = {
  label: "包含樣本內，不下結論",
  tone: "muted",
};

/** 一個結論代碼在畫面上的樣子。 */
export function describeVerdict(verdict: string): StatusPresentation {
  return VERDICT_PRESENTATION[verdict] ?? { label: verdict, tone: "muted" };
}

/** 後端分不出樣本外的期間時，整段回測同樣不下結論，但原因不同。 */
export const UNKNOWN_BOUNDARY_VERDICT: StatusPresentation = {
  label: "不知道樣本外界線，不下結論",
  tone: "muted",
};

type OverallVerdictContext = {
  /** 後端知不知道樣本外從什麼時候開始（`out_of_sample_from` 有沒有值）。 */
  isBoundaryKnown: boolean;
};

/** 整段回測的結論：後端沒有下結論（null）時明說原因，不留白。 */
export function describeOverallVerdict(
  verdict: string | null,
  { isBoundaryKnown }: OverallVerdictContext = { isBoundaryKnown: true },
): StatusPresentation {
  if (verdict !== null) {
    return describeVerdict(verdict);
  }
  return isBoundaryKnown ? NO_OVERALL_VERDICT : UNKNOWN_BOUNDARY_VERDICT;
}
