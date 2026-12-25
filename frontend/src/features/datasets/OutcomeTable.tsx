import type { ReactNode } from "react";

import { DataTable, type DataTableColumn } from "@/components/DataTable";
import { formatCount } from "@/lib/format";
import type { OutcomeSummary } from "@/types/dataset";

import { formatAverageR, formatShare, type OutcomeGroupRow } from "./datasetStatistics";

const SKELETON_ROW_COUNT = 4;

/** 筆數：0 是常見的結果，用較暗的顏色，有筆數的才顯眼。 */
export function renderCount(count: number): ReactNode {
  const color = count === 0 ? "text-muted" : "text-secondary";
  return <span className={`figure ${color}`}>{formatCount(count)}</span>;
}

/** 已經格式化好的數值（比例、平均 R）。 */
export function renderFigure(text: string): ReactNode {
  return <span className="figure whitespace-nowrap text-secondary">{text}</span>;
}

function countColumn(
  id: keyof OutcomeSummary,
  header: string,
  read: (summary: OutcomeSummary) => number,
): DataTableColumn<OutcomeGroupRow> {
  return { id, header, align: "right", render: (row) => renderCount(read(row.summary)) };
}

/**
 * 每一欄都是標籤出現的次數或由它算出來的比例，不是策略績效。
 * 「停利比例」是先到停利的筆數除以有成交的筆數；沒有成交的樣本時顯示破折號。
 */
const OUTCOME_COLUMNS: readonly DataTableColumn<OutcomeGroupRow>[] = [
  {
    id: "group",
    header: "分組",
    render: (row) => <span className="whitespace-nowrap text-muted">{row.group}</span>,
  },
  {
    id: "label",
    header: "項目",
    render: (row) => <span className="figure whitespace-nowrap text-ink">{row.label}</span>,
  },
  countColumn("samples", "樣本", (summary) => summary.samples),
  countColumn("traded", "成交", (summary) => summary.traded),
  countColumn("tp_first", "先到停利", (summary) => summary.tp_first),
  countColumn("sl_first", "先到停損", (summary) => summary.sl_first),
  countColumn("time_expired", "持有到期", (summary) => summary.time_expired),
  countColumn("cancelled", "未成交", (summary) => summary.cancelled),
  countColumn("invalid_setup", "計畫無效", (summary) => summary.invalid_setup),
  countColumn("incomplete", "結果未知", (summary) => summary.incomplete),
  {
    id: "win_rate",
    header: "停利比例",
    align: "right",
    render: (row) => renderFigure(formatShare(row.summary.win_rate)),
  },
  {
    id: "avg_r",
    header: "平均 R",
    align: "right",
    render: (row) => renderFigure(formatAverageR(row.summary.avg_r)),
  },
  {
    id: "avg_r_net",
    header: "平均 R（扣成本）",
    align: "right",
    render: (row) => renderFigure(formatAverageR(row.summary.avg_r_net)),
  },
];

type OutcomeTableProps = {
  /** 還在載入時為 null。 */
  rows: readonly OutcomeGroupRow[] | null;
};

/** 結果分布表：整個資料集與每一種分組底下，各種結果出現的次數。 */
export function OutcomeTable({ rows }: OutcomeTableProps) {
  return (
    <DataTable
      columns={OUTCOME_COLUMNS}
      emptyMessage="這個版本沒有任何樣本。"
      getRowKey={(row) => row.key}
      label="結果分布"
      minWidthClass="min-w-280"
      rows={rows}
      skeletonRowCount={SKELETON_ROW_COUNT}
    />
  );
}
