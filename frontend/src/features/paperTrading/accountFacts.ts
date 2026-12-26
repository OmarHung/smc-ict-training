import type { Fact } from "@/components/FactList";
import {
  formatMoney,
  formatOptionalCount,
  formatPercent,
  formatSignedMoney,
  formatSignedPercent,
} from "@/features/backtesting/backtestFormat";
import { EMPTY_VALUE } from "@/lib/format";
import { describeDirection } from "@/lib/setupLabels";
import type { PaperExposure, PaperRiskState, PaperSnapshot } from "@/types/paperTrading";

import { momentOrEmpty, utcDayOrEmpty } from "./paperFormat";
import { describeBlockReason } from "./paperLabels";

/**
 * 帳戶快照（`snapshot`）整理成畫面上的清單。快照是儲存的 JSON：缺少的值一律是破折號，
 * 不補 0，也不從其他數字推算。所有金額都已扣除交易成本。
 */

/** 當日損益後面附上百分比與是哪一天（「當日」是 UTC 的一天，日期後面標示 UTC）；沒有的部分不顯示。 */
function describeDailyPnl(snapshot: PaperSnapshot): string {
  const amount = formatSignedMoney(snapshot.daily_pnl);
  if (amount === EMPTY_VALUE) {
    return amount;
  }
  const percent = formatSignedPercent(snapshot.daily_pnl_pct);
  const day = snapshot.day === null ? null : utcDayOrEmpty(snapshot.day);
  const details = [percent === EMPTY_VALUE ? null : percent, day].filter(
    (detail): detail is string => detail !== null,
  );
  return details.length === 0 ? amount : `${amount}（${details.join("，")}）`;
}

/** 餘額、權益與損益。 */
export function listBalanceFacts(snapshot: PaperSnapshot): Fact[] {
  return [
    { label: "餘額 Account Balance", value: formatMoney(snapshot.balance) },
    { label: "權益 Equity", value: formatMoney(snapshot.equity) },
    { label: "已實現損益 Realized PnL", value: formatSignedMoney(snapshot.realized_pnl) },
    { label: "未實現損益 Unrealized PnL", value: formatSignedMoney(snapshot.unrealized_pnl) },
    { label: "當日損益 Daily PnL", value: describeDailyPnl(snapshot) },
    { label: "總損益", value: formatSignedMoney(snapshot.total_pnl) },
    { label: "報酬率", value: formatSignedPercent(snapshot.total_return_pct) },
    { label: "起始資金", value: formatMoney(snapshot.initial_equity) },
  ];
}

/** 保證金，以及部位、進場單與交易各有幾筆。 */
export function listMarginFacts(snapshot: PaperSnapshot): Fact[] {
  return [
    { label: "已用保證金", value: formatMoney(snapshot.used_margin) },
    { label: "可用保證金", value: formatMoney(snapshot.available_margin) },
    { label: "還持有的部位 Open Positions", value: formatOptionalCount(snapshot.open_positions) },
    { label: "等待成交的進場單", value: formatOptionalCount(snapshot.pending_orders) },
    {
      label: "已出場的交易 Closed Positions",
      value: formatOptionalCount(snapshot.closed_positions),
    },
    { label: "當日開始時的權益", value: formatMoney(snapshot.day_start_equity) },
  ];
}

/** 曝險（Risk Exposure）：持倉與掛單各佔多少名目金額、打到停損各會虧多少。 */
export function listExposureFacts(exposure: PaperExposure): Fact[] {
  return [
    { label: "曝險比例 exposure_pct", value: formatPercent(exposure.exposure_pct) },
    { label: "持倉的名目金額", value: formatMoney(exposure.open_notional) },
    { label: "掛單的名目金額", value: formatMoney(exposure.pending_notional) },
    { label: "持倉的風險（打到停損）", value: formatMoney(exposure.open_risk) },
    { label: "掛單的風險（打到停損）", value: formatMoney(exposure.pending_risk) },
  ];
}

/** 曝險明細的一列。 */
export interface ExposureRow {
  key: string;
  symbol: string;
  direction: string;
  kind: string;
  notional: string;
  risk: string;
}

/** 每一個部位與掛單各自的曝險。 */
export function listExposureRows(exposure: PaperExposure): ExposureRow[] {
  return (exposure.items ?? []).map((item, index) => ({
    key: `${item.symbol ?? ""}-${item.direction ?? ""}-${index}`,
    symbol: item.symbol ?? EMPTY_VALUE,
    direction: item.direction === null ? EMPTY_VALUE : describeDirection(item.direction),
    kind: item.is_pending === null ? EMPTY_VALUE : item.is_pending ? "掛單" : "持倉",
    notional: formatMoney(item.notional),
    risk: formatMoney(item.risk_amount),
  }));
}

/** 風險狀態：回撤、當日虧損、連續虧損，以及風險限制有沒有讓帳戶停止交易。 */
export function listRiskStateFacts(risk: PaperRiskState): Fact[] {
  return [
    { label: "目前回撤 drawdown_pct", value: formatPercent(risk.drawdown_pct) },
    { label: "權益高點", value: formatMoney(risk.peak_equity) },
    { label: "當日虧損 daily_loss_pct", value: formatPercent(risk.daily_loss_pct) },
    { label: "連續虧損", value: formatOptionalCount(risk.consecutive_losses) },
    { label: "最近一次虧損", value: momentOrEmpty(risk.last_loss_at) },
    { label: "停止交易的時間 halted_at", value: momentOrEmpty(risk.halted_at) },
    { label: "當日虧損鎖定的日期", value: utcDayOrEmpty(risk.daily_loss_locked_on) },
  ];
}

/** 目前擋住新部位的風險限制。 */
export interface RiskBlock {
  /** 是哪一條限制。 */
  label: string;
  /** 後端的說明；沒有時是 null。 */
  detail: string | null;
}

/** 帳戶目前有沒有被風險限制擋住；沒有時是 null。 */
export function resolveRiskBlock(risk: PaperRiskState | null): RiskBlock | null {
  if (risk === null || risk.blocked_by === null) {
    return null;
  }
  return { label: describeBlockReason(risk.blocked_by), detail: risk.blocked_detail };
}
