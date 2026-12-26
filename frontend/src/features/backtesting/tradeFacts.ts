import type { Fact } from "@/components/FactList";
import { EMPTY_VALUE, formatDecimal, formatUtcMinute } from "@/lib/format";
import type { BacktestTrade, TradeSetup } from "@/types/backtest";

import {
  formatMoney,
  formatOptionalR,
  formatRatio,
  formatScore,
  formatSignedMoney,
} from "./backtestFormat";
import { describeSession, describeTrend, describeVolatility } from "./backtestLabels";
import { BEFORE_COSTS_LABEL } from "./backtests";

/**
 * 一筆交易展開之後各段「名稱：值」的內容。沒有值的一律是破折號；
 * 清單是空的寫「無」——那是「確定沒有」，和「不知道」是兩回事。
 */

const NONE_LABEL = "無";
const LIST_SEPARATOR = "、";

/** 交易不在任何時段時，後端分組用的代碼。 */
const NO_SESSION = "none";

type TradeCosts = Pick<BacktestTrade, "fees" | "slippage_cost" | "funding">;

/** 這筆交易付出的交易成本：手續費、滑價與點差、資金費率（收到資金費率時是負的）。 */
export function tradeCost(trade: TradeCosts): number {
  return trade.fees + trade.slippage_cost + trade.funding;
}

function listOrNone(items: readonly string[] | null): string {
  if (items === null) {
    return EMPTY_VALUE;
  }
  return items.length === 0 ? NONE_LABEL : items.join(LIST_SEPARATOR);
}

function priceOrEmpty(price: number | null): string {
  return price === null ? EMPTY_VALUE : formatDecimal(price);
}

/** 成本拆解：從沒有扣成本的損益，一項一項扣到淨損益；R 也分成扣之前與扣之後。 */
export function listCostFacts(trade: BacktestTrade): Fact[] {
  return [
    { label: `損益（${BEFORE_COSTS_LABEL}）`, value: formatSignedMoney(trade.gross_pnl) },
    { label: "手續費", value: formatMoney(trade.fees) },
    { label: "滑價與點差", value: formatMoney(trade.slippage_cost) },
    { label: "資金費率（負值是收入）", value: formatSignedMoney(trade.funding) },
    { label: "淨損益（已扣成本）", value: formatSignedMoney(trade.net_pnl) },
    { label: `R（${BEFORE_COSTS_LABEL}）`, value: formatOptionalR(trade.r_gross) },
    { label: "淨 R（已扣成本）", value: formatOptionalR(trade.r_net) },
  ];
}

/** 這筆交易的計畫與部位大小。 */
export function listPlanFacts(trade: BacktestTrade): Fact[] {
  return [
    { label: "Setup 編號", value: trade.setup_id },
    { label: "Setup 成立時間", value: formatUtcMinute(trade.detected_at) },
    { label: "進場價", value: formatDecimal(trade.entry_price) },
    { label: "停損", value: formatDecimal(trade.stop_loss) },
    { label: "停利", value: formatDecimal(trade.take_profit) },
    { label: "口數", value: formatDecimal(trade.contracts) },
    { label: "名目金額", value: formatMoney(trade.notional) },
    { label: "起始風險（1 R）", value: formatMoney(trade.initial_risk) },
  ];
}

function describeSessions(sessions: readonly string[]): string {
  const codes = sessions.length === 0 ? [NO_SESSION] : sessions;
  return codes.map(describeSession).join(LIST_SEPARATOR);
}

/** 進場當下的環境：交易時段與市場狀態。後端不知道市場狀態時是破折號。 */
export function listContextFacts(trade: BacktestTrade): Fact[] {
  return [
    { label: "交易時段", value: describeSessions(trade.sessions) },
    { label: "趨勢", value: trade.trend === null ? EMPTY_VALUE : describeTrend(trade.trend) },
    {
      label: "波動",
      value: trade.volatility === null ? EMPTY_VALUE : describeVolatility(trade.volatility),
    },
  ];
}

/** 模型在進場當下給的分數；算不出來的是破折號。 */
export function listScoreFacts(scores: BacktestTrade["scores"]): Fact[] {
  return Object.entries(scores).map(([name, score]) => ({ label: name, value: formatScore(score) }));
}

function describeEntryZone(zone: TradeSetup["entry_zone"]): string {
  if (zone === null || zone.low === null || zone.high === null) {
    return EMPTY_VALUE;
  }
  return `${formatDecimal(zone.low)} ～ ${formatDecimal(zone.high)}`;
}

/** 進場當下的 Setup：規則引擎算出來的計畫（還沒有對齊交易所的價格刻度）與各組條件。 */
export function listSetupFacts(setup: TradeSetup): Fact[] {
  return [
    { label: "狀態", value: setup.status ?? EMPTY_VALUE },
    { label: "Setup 類型", value: setup.setup_type ?? EMPTY_VALUE },
    { label: "定義版本", value: setup.definition_version ?? EMPTY_VALUE },
    { label: "高週期方向", value: setup.htf_bias ?? EMPTY_VALUE },
    { label: "成立當下的價格", value: priceOrEmpty(setup.reference_price) },
    { label: "進場區間", value: describeEntryZone(setup.entry_zone) },
    { label: "計畫的進場價", value: priceOrEmpty(setup.entry_price) },
    { label: "計畫的停損", value: priceOrEmpty(setup.stop_loss) },
    { label: "計畫的停利", value: priceOrEmpty(setup.take_profit) },
    { label: "風險報酬比", value: formatRatio(setup.risk_reward) },
    {
      label: "到期時間",
      value: setup.expires_at === null ? EMPTY_VALUE : formatUtcMinute(setup.expires_at),
    },
    { label: "成立的選配條件", value: listOrNone(setup.optional_met) },
    { label: "命中的排除條件", value: listOrNone(setup.hit_exclusions) },
    { label: "沒有通過的必要條件", value: listOrNone(setup.failed_required) },
  ];
}

/** 每一個條件在成立當下是否成立。 */
export function listConditionFacts(setup: TradeSetup): Fact[] {
  return Object.entries(setup.conditions ?? {}).map(([name, isMet]) => ({
    label: name,
    value: isMet ? "成立" : "不成立",
  }));
}

/** 成立依據裡的一個值：數字與文字直接顯示，巢狀的內容以 JSON 文字呈現。 */
export function formatEvidenceValue(value: unknown): string {
  if (value === null || value === undefined) {
    return EMPTY_VALUE;
  }
  if (typeof value === "number") {
    return formatDecimal(value);
  }
  if (typeof value === "boolean") {
    return value ? "是" : "否";
  }
  return typeof value === "string" ? value : JSON.stringify(value);
}

/** Setup 成立的依據（各模型記錄的內容不同），原樣列出。 */
export function listEvidenceFacts(setup: TradeSetup): Fact[] {
  return Object.entries(setup.evidence ?? {}).map(([name, value]) => ({
    label: name,
    value: formatEvidenceValue(value),
  }));
}
