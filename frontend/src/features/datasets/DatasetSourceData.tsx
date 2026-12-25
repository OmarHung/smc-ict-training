import type { ReactNode } from "react";

import { DataTable, type DataTableColumn } from "@/components/DataTable";
import { DETAIL_GRID, DetailItem } from "@/components/DetailList";
import { TimeRange } from "@/components/TimeRange";
import { EMPTY_VALUE, formatCount, formatUtcMinute } from "@/lib/format";
import type { SourceData } from "@/types/dataset";

import { listSourceFunding, listSourceSeries, type SourceSeriesRow } from "./datasets";

const SKELETON_ROW_COUNT = 3;

function renderFigure(value: string): ReactNode {
  return <span className="figure whitespace-nowrap text-secondary">{value}</span>;
}

function renderTime(value: string | null): ReactNode {
  return renderFigure(value === null ? EMPTY_VALUE : formatUtcMinute(value));
}

/** 缺漏的 K 線：不是 0 就用警告色標出來。 */
function renderMissing(count: number): ReactNode {
  return (
    <span className={`figure ${count === 0 ? "text-secondary" : "font-medium text-warning"}`}>
      {formatCount(count)}
    </span>
  );
}

const SERIES_COLUMNS: readonly DataTableColumn<SourceSeriesRow>[] = [
  {
    id: "symbol",
    header: "標的",
    render: (row) => <span className="figure whitespace-nowrap text-ink">{row.symbol}</span>,
  },
  { id: "timeframe", header: "時間框架", render: (row) => renderFigure(row.timeframe) },
  {
    id: "bars",
    header: "K 線數",
    align: "right",
    render: (row) => <span className="figure text-ink">{formatCount(row.series.bars)}</span>,
  },
  { id: "first", header: "第一根", render: (row) => renderTime(row.series.first_bar_time) },
  { id: "last", header: "最後一根", render: (row) => renderTime(row.series.last_bar_time) },
  {
    id: "missing",
    header: "缺漏",
    align: "right",
    render: (row) => renderMissing(row.series.missing_bars),
  },
];

/** 每個標的讀到幾筆資金費率。 */
function FundingCounts({ source }: { source: SourceData }) {
  return (
    <div className="flex flex-col gap-2">
      <p className="text-small text-muted">資金費率筆數</p>
      <ul aria-label="資金費率筆數" className="flex flex-col gap-1 text-secondary">
        {listSourceFunding(source).map(({ symbol, funding }) => (
          <li className="figure" key={symbol}>
            {symbol} {formatCount(funding.count)} 筆
          </li>
        ))}
      </ul>
    </div>
  );
}

type DatasetSourceDataProps = {
  /** 建置實際使用的資料；建置沒有留下紀錄時為 null。 */
  source: SourceData | null;
};

/**
 * 建置實際讀了哪些資料：每個標的、每個時間框架的 K 線數、頭尾與缺漏，
 * 資金費率的筆數，以及含暖機在內的讀取範圍。表格貼齊卡片的邊，其餘內容對齊卡片的內距。
 */
export function DatasetSourceData({ source }: DatasetSourceDataProps) {
  if (source === null) {
    return <p className="px-card text-muted">這個版本沒有記錄實際使用的資料。</p>;
  }

  return (
    <>
      <DataTable
        columns={SERIES_COLUMNS}
        emptyMessage="這個版本沒有讀到任何 K 線。"
        getRowKey={(row) => row.key}
        label="資料來源"
        minWidthClass="min-w-160"
        rows={listSourceSeries(source)}
        skeletonRowCount={SKELETON_ROW_COUNT}
      />
      <div className={`${DETAIL_GRID} px-card`}>
        <FundingCounts source={source} />
        <dl>
          <DetailItem label="讀取範圍（含暖機）">
            <TimeRange end={source.load_end} start={source.load_start} />
          </DetailItem>
        </dl>
      </div>
    </>
  );
}
