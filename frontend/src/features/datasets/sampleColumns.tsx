import type { ReactNode } from "react";

import type { DataTableColumn } from "@/components/DataTable";
import { EMPTY_VALUE, formatDecimal, formatUtcMinute } from "@/lib/format";
import { formatR } from "@/lib/setupFacts";
import { describeDirection, describeOutcome, describeSplit } from "@/lib/setupLabels";
import type { Sample } from "@/types/dataset";

const UNKNOWN = <span className="text-muted">{EMPTY_VALUE}</span>;

/** 展開的明細在頁面上的 id，給展開按鈕的 `aria-controls` 用。 */
export function sampleDetailId(sample: Sample): string {
  return `dataset-sample-${sample.setup_id}`;
}

function priceColumn(
  id: string,
  header: string,
  read: (sample: Sample) => number,
): DataTableColumn<Sample> {
  return {
    id,
    header,
    align: "right",
    render: (sample) => <span className="figure text-ink">{formatDecimal(read(sample))}</span>,
  };
}

function text(value: string): ReactNode {
  return <span className="whitespace-nowrap text-secondary">{value}</span>;
}

/** 以風險為單位的結果；沒有成交的樣本沒有 R。 */
function renderRealizedR(sample: Sample): ReactNode {
  const realized = sample.label?.realized_r ?? null;
  return realized === null ? UNKNOWN : <span className="figure text-ink">{formatR(realized)}</span>;
}

/**
 * 明細以外的欄位。成立時間與交易計畫是成立當下已知的；
 * 結果、R 與切分來自標籤，是成立之後才發生的（展開的明細裡會另外標示）。
 */
export const SAMPLE_COLUMNS: readonly DataTableColumn<Sample>[] = [
  {
    id: "detected_at",
    header: "成立時間",
    render: (sample) => (
      <span className="figure whitespace-nowrap text-secondary">
        {formatUtcMinute(sample.detected_at)}
      </span>
    ),
  },
  {
    id: "symbol",
    header: "標的",
    render: (sample) => (
      <>
        <span className="figure whitespace-nowrap text-ink">{sample.symbol}</span>
        <span className="figure block text-small text-muted">{sample.timeframe}</span>
      </>
    ),
  },
  {
    id: "definition",
    header: "定義",
    render: (sample) => <span className="figure whitespace-nowrap text-secondary">{sample.definition}</span>,
  },
  { id: "direction", header: "方向", render: (sample) => text(describeDirection(sample.direction)) },
  priceColumn("entry", "進場", (sample) => sample.entry_price),
  priceColumn("stop_loss", "停損", (sample) => sample.stop_loss),
  priceColumn("take_profit", "停利", (sample) => sample.take_profit),
  {
    id: "outcome",
    header: "結果",
    render: (sample) => (sample.label === null ? UNKNOWN : text(describeOutcome(sample.label.outcome))),
  },
  { id: "realized_r", header: "R", align: "right", render: renderRealizedR },
  {
    id: "split",
    header: "切分",
    render: (sample) => {
      const split = sample.label?.split ?? null;
      return split === null ? UNKNOWN : text(describeSplit(split));
    },
  },
];

/** 最後一欄：展開 / 收合這筆樣本的明細。 */
export function buildDetailColumn(
  expanded: ReadonlySet<string>,
  onToggle: (setupId: string) => void,
): DataTableColumn<Sample> {
  return {
    id: "detail",
    header: "明細",
    align: "right",
    isPinned: true,
    render: (sample) => {
      const isExpanded = expanded.has(sample.setup_id);
      return (
        <button
          aria-controls={sampleDetailId(sample)}
          aria-expanded={isExpanded}
          className="cursor-pointer whitespace-nowrap text-ink underline decoration-control underline-offset-4 hover:decoration-ink"
          onClick={() => onToggle(sample.setup_id)}
          type="button"
        >
          {isExpanded ? "收合" : "展開"}
        </button>
      );
    },
  };
}
