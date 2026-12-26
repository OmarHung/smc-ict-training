import type { ReactNode } from "react";

import type { DataTableColumn } from "@/components/DataTable";
import { StatusBadge } from "@/components/StatusBadge";
import { formatCount } from "@/lib/format";
import type { GroupMetric } from "@/types/backtest";

import {
  formatDuration,
  formatMoney,
  formatOptionalR,
  formatRate,
  formatRateRange,
  formatRatio,
  formatSignedMoney,
} from "./backtestFormat";
import { describeGroupKey } from "./backtestLabels";
import { BEFORE_COSTS_LABEL } from "./backtests";
import { groupCost } from "./groupMetricRows";

/** 樣本太少的分組旁邊的標記。 */
export const SMALL_SAMPLE_LABEL = "樣本太少";

function figure(text: string): ReactNode {
  return <span className="figure whitespace-nowrap text-ink">{text}</span>;
}

/** 沒有扣成本的數字只當作對照，用比較淡的顏色，不和已扣成本的數字搶注意力。 */
function mutedFigure(text: string): ReactNode {
  return <span className="figure whitespace-nowrap text-muted">{text}</span>;
}

function figureColumn(
  id: string,
  header: string,
  format: (group: GroupMetric) => string,
): DataTableColumn<GroupMetric> {
  return { id, header, align: "right", render: (group) => figure(format(group)) };
}

function beforeCostsColumn(
  id: string,
  header: string,
  format: (group: GroupMetric) => string,
): DataTableColumn<GroupMetric> {
  return {
    id,
    header: `${header}（${BEFORE_COSTS_LABEL}）`,
    align: "right",
    render: (group) => mutedFigure(format(group)),
  };
}

/** 分組的名稱；交易不到 30 筆的分組緊跟著「樣本太少」的標記。 */
function renderGroup(group: GroupMetric): ReactNode {
  return (
    <span className="flex flex-col items-start gap-1">
      <span className="whitespace-nowrap text-ink">
        {describeGroupKey(group.dimension, group.key)}
      </span>
      {group.is_small_sample && <StatusBadge label={SMALL_SAMPLE_LABEL} tone="warning" />}
    </span>
  );
}

/**
 * 分組績效的欄位。沒有特別標示的都已扣除交易成本；最後兩欄是沒有扣成本的對照。
 * 淨損益不依正負上色：分組的數字是用來比較各組，不是成果。
 */
export const GROUP_METRIC_COLUMNS: readonly DataTableColumn<GroupMetric>[] = [
  { id: "group", header: "分組", render: renderGroup },
  figureColumn("trades", "筆數", (group) => formatCount(group.trades)),
  figureColumn(
    "wins_losses",
    "獲利 / 虧損",
    (group) => `${formatCount(group.wins)} / ${formatCount(group.losses)}`,
  ),
  figureColumn("win_rate", "勝率", (group) => formatRate(group.win_rate)),
  figureColumn("win_rate_interval", "勝率的 95% 信賴區間", (group) =>
    formatRateRange({ low: group.win_rate_low, high: group.win_rate_high }),
  ),
  figureColumn("net_profit", "淨損益", (group) => formatSignedMoney(group.net_profit)),
  figureColumn("profit_factor", "獲利因子", (group) => formatRatio(group.profit_factor)),
  figureColumn("expectancy", "期望值", (group) => formatSignedMoney(group.expectancy)),
  figureColumn("average_r", "平均 R", (group) => formatOptionalR(group.average_r)),
  figureColumn("total_r", "總 R", (group) => formatOptionalR(group.total_r)),
  figureColumn("average_win_r", "平均獲利 R", (group) => formatOptionalR(group.average_win_r)),
  figureColumn("average_loss_r", "平均虧損 R", (group) => formatOptionalR(group.average_loss_r)),
  figureColumn("average_holding", "平均持有時間", (group) =>
    formatDuration(group.average_holding_seconds),
  ),
  figureColumn("cost", "成本", (group) => formatMoney(groupCost(group))),
  beforeCostsColumn("gross_profit", "損益", (group) =>
    formatSignedMoney(group.gross_profit_before_costs),
  ),
  beforeCostsColumn("average_r_before_costs", "平均 R", (group) =>
    formatOptionalR(group.average_r_before_costs),
  ),
];
