import { EMPTY_VALUE, formatCount, formatFixed, formatUtcMinute } from "@/lib/format";
import type { BacktestMetrics, MetricRatio } from "@/types/backtest";

import {
  formatDuration,
  formatMoney,
  formatOptionalCount,
  formatOptionalR,
  formatPercent,
  formatRate,
  formatRateRange,
  formatRatio,
  formatRRange,
  formatSignedMoney,
  formatSignedPercent,
} from "./backtestFormat";
import { BEFORE_COSTS_LABEL } from "./backtests";

/**
 * 把一個策略的績效報告整理成「名稱：值」的清單。報告裡沒有的值顯示破折號；
 * 算不出來的指標把後端給的原因放在值的旁邊。這裡只排版，不從數字推論任何結論。
 */

/** 清單裡的一項：值，以及值旁邊的說明（信賴區間、算不出來的原因）。 */
export interface PerformanceFact {
  label: string;
  value: string;
  /** 沒有說明時是 null。 */
  note: string | null;
}

const NOTE_SEPARATOR = "；";
const INTERVAL_LABEL = "95% 區間";
const R_FRACTION_DIGITS = 2;

/** 比值算不出來、後端卻沒有附上原因時的說明：不留白，也不替後端編一個原因。 */
export const NO_REASON_GIVEN = "後端沒有說明原因";

/** 還在回撤裡、權益沒有回到先前的高點。 */
export const NOT_RECOVERED = "尚未回復";

function fact(label: string, value: string, note: string | null = null): PerformanceFact {
  return { label, value, note };
}

/** 值後面加上單位；沒有值的時候只有破折號，不帶單位。 */
function withUnit(value: string, unit: string): string {
  return value === EMPTY_VALUE ? value : `${value} ${unit}`;
}

function joinNotes(notes: readonly (string | null)[]): string | null {
  const present = notes.filter((note): note is string => note !== null);
  return present.length === 0 ? null : present.join(NOTE_SEPARATOR);
}

/** 後端說明某個指標為什麼算不出來（`metrics.unavailable`）；沒有說明時是 null。 */
function reasonFor(metrics: BacktestMetrics, metric: string): string | null {
  return metrics.unavailable?.[metric] ?? null;
}

/** 信賴區間的說明；區間不完整（顯示成破折號）時不附說明。 */
function intervalNote(range: string): string | null {
  return range === EMPTY_VALUE ? null : `${INTERVAL_LABEL} ${range}`;
}

function formatTime(value: string | null): string {
  return value === null ? EMPTY_VALUE : formatUtcMinute(value);
}

/** 獲利、虧損、持平各幾筆；三個數字都沒有時不附說明。 */
function describeOutcomeCounts(metrics: BacktestMetrics): string | null {
  const { wins, losses, breakeven } = metrics;
  if (wins === null && losses === null && breakeven === null) {
    return null;
  }
  const counts = [
    `獲利 ${formatOptionalCount(wins)}`,
    `虧損 ${formatOptionalCount(losses)}`,
    `持平 ${formatOptionalCount(breakeven)}`,
  ];
  return counts.join(" · ");
}

/** 「總覽」裡會附上後端原因的指標；其餘算不出來的指標另外列在清單裡。 */
const OVERVIEW_METRICS: readonly string[] = [
  "win_rate",
  "profit_factor",
  "expectancy",
  "average_r",
  "total_r",
  "average_win_r",
  "average_loss_r",
  "best_trade_r",
  "worst_trade_r",
];

/** 權益與交易筆數：這個策略從多少錢做到多少錢、做了幾筆。 */
function listAccountFacts(metrics: BacktestMetrics): PerformanceFact[] {
  return [
    fact("起始權益", formatMoney(metrics.initial_equity)),
    fact("期末權益", formatMoney(metrics.final_equity)),
    fact("回測天數", withUnit(formatOptionalCount(metrics.days), "天")),
    fact("交易筆數", formatOptionalCount(metrics.trades), describeOutcomeCounts(metrics)),
  ];
}

/** 每筆交易的統計。算不出來的值旁邊是後端給的原因。 */
function listTradeFacts(metrics: BacktestMetrics): PerformanceFact[] {
  const reason = (metric: string) => reasonFor(metrics, metric);
  const winRateRange = intervalNote(formatRateRange(metrics.win_rate_interval));
  const averageRRange = intervalNote(formatRRange(metrics.average_r_interval));

  return [
    fact("勝率", formatRate(metrics.win_rate), joinNotes([winRateRange, reason("win_rate")])),
    fact("獲利因子", formatRatio(metrics.profit_factor), reason("profit_factor")),
    fact("期望值（每筆平均淨損益）", formatSignedMoney(metrics.expectancy), reason("expectancy")),
    fact("平均 R", formatOptionalR(metrics.average_r), joinNotes([averageRRange, reason("average_r")])),
    fact("總 R", formatOptionalR(metrics.total_r), reason("total_r")),
    fact("平均獲利 R", formatOptionalR(metrics.average_win_r), reason("average_win_r")),
    fact("平均虧損 R", formatOptionalR(metrics.average_loss_r), reason("average_loss_r")),
    fact("最佳一筆", formatOptionalR(metrics.best_trade_r), reason("best_trade_r")),
    fact("最差一筆", formatOptionalR(metrics.worst_trade_r), reason("worst_trade_r")),
  ];
}

/** 總覽：權益、交易筆數、勝率、獲利因子、期望值與各種 R（都已扣除交易成本）。 */
export function listOverviewFacts(metrics: BacktestMetrics): PerformanceFact[] {
  return [...listAccountFacts(metrics), ...listTradeFacts(metrics)];
}

/** 算不出來的指標與原因。 */
export interface UnavailableMetric {
  /** 後端的指標代碼。 */
  metric: string;
  reason: string;
}

/** 後端說算不出來、但不在「總覽」裡的指標（之後新增的）：另外列出來，原因不會被吃掉。 */
export function listOtherUnavailable(metrics: BacktestMetrics): UnavailableMetric[] {
  return Object.entries(metrics.unavailable ?? {})
    .filter(([metric]) => !OVERVIEW_METRICS.includes(metric))
    .map(([metric, reason]) => ({ metric, reason }));
}

/** 回撤回復了沒有：有回復的時間就顯示；有過回撤但還沒回復要明說；沒有回撤時沒有這件事。 */
function describeRecovery(metrics: BacktestMetrics): string {
  if (metrics.max_drawdown_recovered_at !== null) {
    return formatUtcMinute(metrics.max_drawdown_recovered_at);
  }
  return metrics.max_drawdown_peak_time === null ? EMPTY_VALUE : NOT_RECOVERED;
}

/** 最大回撤：比例、金額、高點與谷底的時間，以及權益有沒有回到先前的高點。 */
export function listDrawdownFacts(metrics: BacktestMetrics): PerformanceFact[] {
  return [
    fact("最大回撤", formatPercent(metrics.max_drawdown_pct)),
    fact("回撤金額", formatMoney(metrics.max_drawdown_amount)),
    fact("高點時間", formatTime(metrics.max_drawdown_peak_time)),
    fact("谷底時間", formatTime(metrics.max_drawdown_trough_time)),
    fact("回復時間", describeRecovery(metrics)),
  ];
}

/** 比值算不出來時的原因：先用比值自己帶的，其次是 `unavailable` 裡的；都沒有也不留白。 */
function ratioNote(metrics: BacktestMetrics, metric: string, ratio: MetricRatio | null): string | null {
  if (ratio !== null && ratio.value !== null) {
    return null;
  }
  return ratio?.reason ?? reasonFor(metrics, metric) ?? NO_REASON_GIVEN;
}

function ratioFact(
  metrics: BacktestMetrics,
  label: string,
  metric: string,
  ratio: MetricRatio | null,
): PerformanceFact {
  return fact(label, formatRatio(ratio?.value), ratioNote(metrics, metric, ratio));
}

/** Sharpe / Sortino / Calmar。算不出來的是破折號加上原因，不是 0。 */
export function listRatioFacts(metrics: BacktestMetrics): PerformanceFact[] {
  return [
    ratioFact(metrics, "Sharpe", "sharpe", metrics.sharpe),
    ratioFact(metrics, "Sortino", "sortino", metrics.sortino),
    ratioFact(metrics, "Calmar", "calmar", metrics.calmar),
  ];
}

/** 持有時間，以及依出場先後最長的連勝與連敗。 */
export function listHoldingFacts(metrics: BacktestMetrics): PerformanceFact[] {
  return [
    fact("平均持有時間", formatDuration(metrics.average_holding_seconds)),
    fact("持有時間中位數", formatDuration(metrics.median_holding_seconds)),
    fact("最長連勝", withUnit(formatOptionalCount(metrics.max_consecutive_wins), "筆")),
    fact("最長連敗", withUnit(formatOptionalCount(metrics.max_consecutive_losses), "筆")),
  ];
}

/** 成本以 R 表示時不帶正負號：它是被吃掉的量，不是損益。 */
function formatCostR(value: number | null): string {
  return withUnit(value === null ? EMPTY_VALUE : formatFixed(value, R_FRACTION_DIGITS), "R");
}

/** 成本占未扣成本獲利的比例。未扣成本的損益不是正的時後端不算這個比例，原因寫在旁邊。 */
function describeCostShare(metrics: BacktestMetrics): PerformanceFact {
  const share = metrics.costs?.share_of_gross_profit_pct ?? null;
  const gross = metrics.gross_profit_before_costs;
  const hasNoGrossProfit = share === null && gross !== null && gross <= 0;
  return fact(
    `成本占獲利（${BEFORE_COSTS_LABEL}）的比例`,
    formatPercent(share),
    hasNoGrossProfit ? `${BEFORE_COSTS_LABEL}的損益不是正的，沒有這個比例` : null,
  );
}

/** 成本表格下方的兩個數字：平均每筆被成本吃掉幾 R、成本占未扣成本獲利的比例。 */
export function listCostFacts(metrics: BacktestMetrics): PerformanceFact[] {
  return [
    fact("平均每筆交易的成本", formatCostR(metrics.costs?.average_cost_r ?? null)),
    describeCostShare(metrics),
  ];
}

/** 沒有扣成本的數字，只當作對照：每一項的名稱都標明「未扣成本」。 */
export function listBeforeCostFacts(metrics: BacktestMetrics): PerformanceFact[] {
  const label = (name: string) => `${name}（${BEFORE_COSTS_LABEL}）`;
  return [
    fact(label("總報酬率"), formatSignedPercent(metrics.total_return_before_costs_pct)),
    fact(label("價格損益"), formatSignedMoney(metrics.gross_profit_before_costs)),
    fact(label("平均 R"), formatOptionalR(metrics.average_r_before_costs)),
  ];
}

/**
 * 停損移動的次數。停損是每一根撮合 K 線收盤才更新、下一根才生效的；
 * 有幾次「那一根的價格也到過新的停損價」就明說，因為即時移動的停損在那幾次會出場。
 */
function describeStopMoves(metrics: BacktestMetrics): PerformanceFact {
  const retraced = metrics.stop_moves_retraced ?? null;
  const note =
    retraced === null || retraced <= 0
      ? null
      : `其中 ${formatCount(retraced)} 次，那一根 K 線的價格也到過新的停損價：停損是每根收盤才更新的，即時移動的停損會在那一根出場`;
  return fact(
    "停損移動（保本、移動停損）",
    withUnit(formatOptionalCount(metrics.stop_moves), "次"),
    note,
  );
}

/** 訊號與回測過程中發生的事：送進決策引擎的 Setup、資金費率結算、強制平倉、停止交易的時間、停損移動。 */
export function listActivityFacts(metrics: BacktestMetrics): PerformanceFact[] {
  return [
    fact("送進決策引擎的 Setup", withUnit(formatOptionalCount(metrics.signals), "個")),
    fact("資金費率結算", withUnit(formatOptionalCount(metrics.funding_settlements), "次")),
    fact("回測結束時強制平倉", withUnit(formatOptionalCount(metrics.forced_exits), "筆")),
    fact("風險限制讓策略停止開新倉的時間", formatTime(metrics.halted_at)),
    fact("帳戶權益歸零的時間", formatTime(metrics.depleted_at)),
    describeStopMoves(metrics),
  ];
}
