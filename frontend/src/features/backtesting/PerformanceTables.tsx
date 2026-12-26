import type { ReactNode } from "react";

import { DataTable, type DataTableColumn } from "@/components/DataTable";
import type { BacktestMetrics, MonthlyReturn, TradeStats } from "@/types/backtest";

import {
  formatDuration,
  formatMoney,
  formatOptionalCount,
  formatOptionalR,
  formatPercent,
  formatRate,
  formatRatio,
  formatSignedMoney,
  formatSignedPercent,
} from "./backtestFormat";
import { PerformanceFactList } from "./PerformanceFactList";
import { listCostFacts } from "./performanceFacts";
import {
  listCostRows,
  listDirectionRows,
  listMonthlyRows,
  type CostRow,
  type DirectionRow,
} from "./performanceRows";

/** 績效報告裡的三張表格：多 / 空表現、每月報酬、交易成本。數字都不上色，只照實顯示。 */

function figure(text: string): ReactNode {
  return <span className="figure whitespace-nowrap text-ink">{text}</span>;
}

function label(text: string): ReactNode {
  return <span className="whitespace-nowrap text-secondary">{text}</span>;
}

type TableSectionProps = {
  title: string;
  note: string;
  children: ReactNode;
};

/** 內容是表格的一段：標題與說明對齊卡片的內距，表格自己貼齊卡片的邊。 */
function TableSection({ title, note, children }: TableSectionProps) {
  return (
    <div className="flex min-w-0 flex-col gap-3">
      <h3 className="px-card text-small font-medium text-ink">{title}</h3>
      <p className="px-card text-small text-muted">{note}</p>
      {children}
    </div>
  );
}

function NoData({ children }: { children: string }) {
  return <p className="px-card text-muted">{children}</p>;
}

type MetricsProps = {
  metrics: BacktestMetrics;
};

/** 多 / 空其中一邊的一個數字；報告沒有那一邊時整列是破折號。 */
function directionColumn(
  id: string,
  header: string,
  format: (stats: TradeStats | null) => string,
): DataTableColumn<DirectionRow> {
  return { id, header, align: "right", render: (row) => figure(format(row.stats)) };
}

const DIRECTION_COLUMNS: readonly DataTableColumn<DirectionRow>[] = [
  { id: "direction", header: "方向", render: (row) => label(row.label) },
  directionColumn("trades", "筆數", (stats) => formatOptionalCount(stats?.trades)),
  directionColumn("win_rate", "勝率", (stats) => formatRate(stats?.win_rate)),
  directionColumn("net_profit", "淨損益", (stats) => formatSignedMoney(stats?.net_profit)),
  directionColumn("profit_factor", "獲利因子", (stats) => formatRatio(stats?.profit_factor)),
  directionColumn("average_r", "平均 R", (stats) => formatOptionalR(stats?.average_r)),
  directionColumn("expectancy", "期望值", (stats) => formatSignedMoney(stats?.expectancy)),
  directionColumn("holding", "平均持有時間", (stats) =>
    formatDuration(stats?.average_holding_seconds),
  ),
];

/** 做多與做空各自的表現。 */
export function DirectionSection({ metrics }: MetricsProps) {
  return (
    <TableSection
      note="做多與做空各自的統計；沒有交易的那一邊算不出來的值顯示破折號。"
      title="多 / 空表現 Long & Short"
    >
      <DataTable
        columns={DIRECTION_COLUMNS}
        emptyMessage="績效報告沒有多 / 空的統計（沒有資料）。"
        getRowKey={(row) => row.key}
        label="多 / 空表現"
        minWidthClass="min-w-200"
        rows={listDirectionRows(metrics)}
        skeletonRowCount={0}
      />
    </TableSection>
  );
}

function monthlyColumn(
  id: string,
  header: string,
  format: (month: MonthlyReturn) => string,
): DataTableColumn<MonthlyReturn> {
  return { id, header, align: "right", render: (month) => figure(format(month)) };
}

const MONTHLY_COLUMNS: readonly DataTableColumn<MonthlyReturn>[] = [
  { id: "month", header: "月份 (UTC)", render: (month) => figure(month.month) },
  monthlyColumn("start_equity", "期初權益", (month) => formatMoney(month.start_equity)),
  monthlyColumn("end_equity", "期末權益", (month) => formatMoney(month.end_equity)),
  monthlyColumn("net_profit", "淨損益", (month) => formatSignedMoney(month.net_profit)),
  monthlyColumn("return_pct", "報酬率", (month) => formatSignedPercent(month.return_pct)),
  monthlyColumn("trades", "當月出場筆數", (month) => formatOptionalCount(month.trades)),
];

/** 每個 UTC 月份的權益報酬率（含未實現損益）與當月出場的筆數。報告沒有這一段時說沒有資料。 */
export function MonthlySection({ metrics }: MetricsProps) {
  return (
    <TableSection
      note="以權益計算（含未實現損益）；筆數是當月出場的交易。"
      title="每月報酬 Monthly Returns"
    >
      <DataTable
        columns={MONTHLY_COLUMNS}
        emptyMessage="績效報告沒有每月報酬（沒有資料）。"
        getRowKey={(month) => month.month}
        label="每月報酬"
        minWidthClass="min-w-160"
        rows={listMonthlyRows(metrics)}
        skeletonRowCount={0}
      />
    </TableSection>
  );
}

const COST_COLUMNS: readonly DataTableColumn<CostRow>[] = [
  { id: "cost", header: "成本項目", render: (row) => label(row.label) },
  { id: "amount", header: "金額", align: "right", render: (row) => figure(formatMoney(row.amount)) },
  {
    id: "return_pct",
    header: "占起始資金",
    align: "right",
    render: (row) => figure(formatPercent(row.returnPct)),
  },
];

const NO_COST_DATA = "績效報告沒有交易成本的明細（沒有資料）。";

/** 手續費、滑價與點差、資金費率各自吃掉多少；這些都已經從上面的績效裡扣掉了。 */
export function CostSection({ metrics }: MetricsProps) {
  const rows = listCostRows(metrics);

  return (
    <TableSection
      note="這些成本已經從上面的績效裡扣掉。資金費率是負值時代表收到資金費（收入），不是成本。"
      title="交易成本 Costs"
    >
      {rows.length === 0 ? (
        <NoData>{NO_COST_DATA}</NoData>
      ) : (
        <>
          <DataTable
            columns={COST_COLUMNS}
            emptyMessage={NO_COST_DATA}
            getRowKey={(row) => row.key}
            label="交易成本"
            minWidthClass="min-w-120"
            rows={rows}
            skeletonRowCount={0}
          />
          <div className="px-card">
            <PerformanceFactList facts={listCostFacts(metrics)} label="成本的影響" />
          </div>
        </>
      )}
    </TableSection>
  );
}
