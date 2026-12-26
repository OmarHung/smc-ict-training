import {
  describeDecision,
  describeDecisionReason,
  describeEntryOrder,
  describeExitReason,
  describeFillKind,
  describeOrderOutcome,
} from "@/features/backtesting/backtestLabels";
import type { PaperSignal } from "@/types/paperTrading";

import { toPaperWording } from "./paperWording";

/**
 * 模擬交易後端代碼的中文名稱。撮合引擎與回測相同，所以大部分的代碼沿用回測的名稱（用語換成模擬交易）；
 * 這裡只補上模擬交易才有的代碼。後端新增、這裡還不認得的代碼原樣顯示，不會變成空白。
 */

type Labels = Readonly<Record<string, string>>;

/** 模擬交易停止時以最後一根的收盤價平倉、或取消進場單（backend 的 SESSION_END）。 */
const SESSION_END = "session_end";

const STOP_REASON_LABELS: Labels = {
  requested: "使用者停止",
  expired: "到期自動停止",
  depleted: "權益歸零",
};

const ORDER_STATUS_LABELS: Labels = {
  pending: "等待成交",
  cancelled: "已取消",
  [SESSION_END]: "模擬交易停止時取消",
};

const TRANSACTION_KIND_LABELS: Labels = {
  funding: "資金費率結算 Funding",
  [SESSION_END]: "模擬交易停止時平倉 Session end",
};

/** 決策引擎與風險限制的每一項檢查在檢查什麼（backend 的 DecisionCheck / RiskCheck 的 `name`）。 */
const CHECK_NAME_LABELS: Labels = {
  setup_rules: "規則引擎的判定",
  market_conditions: "方向 / 時段 / 市場狀態的篩選",
  risk_reward: "風險報酬比",
  stop_loss: "停損距離",
  model_filter: "模型分數門檻",
  position_size: "部位大小",
  risk_limits: "風險限制",
  max_leverage: "槓桿上限",
  max_daily_loss: "當日虧損上限",
  max_drawdown: "回撤上限",
  max_open_positions: "同時持有的部位上限",
  max_total_exposure: "總曝險上限",
  symbol_exposure: "同一個標的的部位與掛單",
  consecutive_losses: "連續虧損後的冷卻",
  correlated_risk: "相關商品同方向的風險上限",
};

/** 訊號可以依哪些決定篩選；順序是畫面上選單的順序。 */
export const SIGNAL_ACTIONS: readonly string[] = ["buy", "sell", "wait", "reject"];

/** 帳戶為什麼停止。 */
export function describeStopReason(code: string): string {
  return STOP_REASON_LABELS[code] ?? code;
}

/** 交易怎麼出場的。 */
export function describePaperExitReason(code: string): string {
  return TRANSACTION_KIND_LABELS[code] ?? toPaperWording(describeExitReason(code));
}

/** 一筆交易明細的種類：進場、某一種出場，或資金費率結算。 */
export function describeTransactionKind(code: string): string {
  return TRANSACTION_KIND_LABELS[code] ?? toPaperWording(describeFillKind(code));
}

/** 進場單目前的狀態。 */
export function describePaperOrderStatus(code: string): string {
  return ORDER_STATUS_LABELS[code] ?? toPaperWording(describeOrderOutcome(code));
}

/** 進場單的種類（限價、市價…）。 */
export function describeOrderType(code: string): string {
  return describeEntryOrder(code);
}

/** 決策引擎的動作（買進、賣出、等待、拒絕）。 */
export function describeSignalAction(code: string): string {
  return describeDecision(code);
}

/** 一個訊號的決定；沒有進場時帶上原因（哪一項檢查沒過、是哪一條風險限制）。 */
export function describeSignalDecision(signal: Pick<PaperSignal, "action" | "reason">): string {
  return describeDecision(signal.reason === null ? signal.action : `${signal.action}:${signal.reason}`);
}

/**
 * 決策或風險限制的一項檢查「在檢查什麼」。名稱本身不帶結論：通過與否由旁邊的標記表示，
 * 所以不沿用「沒有下單的原因」那一套說法（「風險報酬比不足」配上「通過」會讓人看錯）。
 */
export function describeCheckName(code: string): string {
  return CHECK_NAME_LABELS[code] ?? code;
}

/** 擋住新部位的是哪一條風險限制（沒有下單的原因）。 */
export function describeBlockReason(code: string): string {
  return describeDecisionReason(code);
}
