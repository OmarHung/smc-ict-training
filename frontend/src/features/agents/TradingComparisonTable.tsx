import { DataTable, type DataTableColumn } from "@/components/DataTable";
import { StatusBadge } from "@/components/StatusBadge";
import { formatOptionalCount, formatRInterval } from "@/features/backtesting/backtestFormat";
import { EMPTY_VALUE, formatUtcMinute } from "@/lib/format";
import type { TradingComparison } from "@/types/agents";

import { presentConclusion } from "./agentLabels";
import { figureCell, figureColumn } from "./cells";

type Difference = TradingComparison["reviews"][number]["vs_take_all"];

interface ComparisonRow {
  key: string;
  name: string;
  approved: number | null;
  vsNone: Difference;
  vsAll: Difference;
  vsFirst: Difference;
}

/** 一個差異：平均、95% 區間，以及後端的結論。沒有比較對象時是破折號。 */
function renderDifference(difference: Difference) {
  if (difference === null) {
    return <span className="text-muted">{EMPTY_VALUE}</span>;
  }
  return (
    <span className="flex flex-col items-start gap-1">
      {figureCell(formatRInterval(difference))}
      {difference.conclusion !== null && (
        <StatusBadge {...presentConclusion(difference.conclusion)} />
      )}
    </span>
  );
}

const COLUMNS: readonly DataTableColumn<ComparisonRow>[] = [
  {
    id: "name",
    header: "依誰的判斷",
    render: (row) => <span className="text-ink">{row.name}</span>,
  },
  figureColumn("approved", "核准", (row) => formatOptionalCount(row.approved)),
  { id: "vs_all", header: "比全部照做", render: (row) => renderDifference(row.vsAll) },
  { id: "vs_none", header: "比全部不做", render: (row) => renderDifference(row.vsNone) },
];

const FIRST_COLUMN: DataTableColumn<ComparisonRow> = {
  id: "vs_first",
  header: "比第一份",
  render: (row) => renderDifference(row.vsFirst),
};

type TradingComparisonTableProps = {
  comparison: TradingComparison;
  /** 每一份判斷的名稱，順序與後端回傳的相同。 */
  names: readonly string[];
  label: string;
};

/** 每個 Setup 平均差多少 R：核准就得到它的淨 R，不核准是 0。樣本不夠時後端不下結論。 */
export function TradingComparisonTable({ comparison, names, label }: TradingComparisonTableProps) {
  const rows = comparison.reviews.map((review, index) => ({
    key: String(index),
    name: names[index] ?? `第 ${index + 1} 份`,
    approved: review.approved_count,
    vsNone: review.vs_take_none,
    vsAll: review.vs_take_all,
    vsFirst: review.vs_first,
  }));
  const hasFirst = rows.some((row) => row.vsFirst !== null);
  const range =
    comparison.start === null || comparison.end === null
      ? ""
      : `（${formatUtcMinute(comparison.start)} → ${formatUtcMinute(comparison.end)}）`;

  return (
    <div className="flex flex-col gap-3">
      <p className="px-card text-secondary">
        共 <span className="figure text-ink">{formatOptionalCount(comparison.setup_count)}</span>{" "}
        個有結果的 Setup{range}，全部照做平均{" "}
        <span className="figure text-ink">{formatRInterval(comparison.take_all)}</span>
      </p>
      <DataTable
        columns={hasFirst ? [...COLUMNS, FIRST_COLUMN] : COLUMNS}
        emptyMessage="沒有可以比較的判斷。"
        getRowKey={(row) => row.key}
        label={label}
        minWidthClass="min-w-200"
        rows={rows}
        skeletonRowCount={1}
      />
    </div>
  );
}
