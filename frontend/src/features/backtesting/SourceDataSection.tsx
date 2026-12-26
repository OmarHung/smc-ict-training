import type { ReactNode } from "react";

import { DataTable, type DataTableColumn } from "@/components/DataTable";
import { FactList } from "@/components/FactList";
import { EMPTY_VALUE, formatCount, formatUtcMinute } from "@/lib/format";
import type { BacktestDetail, BacktestSourceData } from "@/types/backtest";

import {
  listFundingRows,
  listSourceFacts,
  listSourceSeries,
  type FundingRow,
  type SourceSeriesRow,
} from "./specSummary";

const SKELETON_ROW_COUNT = 2;
const HEADING = "text-small font-medium text-ink";

const DATA_NOTE =
  "同一份設定（設定指紋相同）加上同一批市場資料（資料檢查碼相同），會得到同一份結果。回測只使用資料庫裡已有的 K 線與資金費率，不會自動下載。";

function figure(text: string, className = "text-secondary"): ReactNode {
  return <span className={`figure whitespace-nowrap ${className}`}>{text}</span>;
}

function count(value: number | null): string {
  return value === null ? EMPTY_VALUE : formatCount(value);
}

function time(value: string | null): string {
  return value === null ? EMPTY_VALUE : formatUtcMinute(value);
}

/** 缺漏的 K 線：有缺漏時用琥珀色標出來，沒有缺漏就是一般的數字。 */
function renderMissingBars(row: SourceSeriesRow): ReactNode {
  const hasGap = row.missingBars !== null && row.missingBars > 0;
  return figure(count(row.missingBars), hasGap ? "text-warning" : "text-secondary");
}

const SERIES_COLUMNS: readonly DataTableColumn<SourceSeriesRow>[] = [
  { id: "symbol", header: "標的", render: (row) => figure(row.symbol, "text-ink") },
  { id: "timeframe", header: "時間框架", render: (row) => figure(row.timeframe) },
  { id: "bars", header: "K 線根數", align: "right", render: (row) => figure(count(row.bars)) },
  { id: "missing_bars", header: "缺漏根數", align: "right", render: renderMissingBars },
  { id: "first_bar_time", header: "第一根", render: (row) => figure(time(row.firstBarTime)) },
  { id: "last_bar_time", header: "最後一根", render: (row) => figure(time(row.lastBarTime)) },
];

const FUNDING_COLUMNS: readonly DataTableColumn<FundingRow>[] = [
  { id: "symbol", header: "標的", render: (row) => figure(row.symbol, "text-ink") },
  { id: "count", header: "資金費率筆數", align: "right", render: (row) => figure(count(row.count)) },
  { id: "first_time", header: "第一筆", render: (row) => figure(time(row.firstTime)) },
  { id: "last_time", header: "最後一筆", render: (row) => figure(time(row.lastTime)) },
];

type SourceTablesProps = {
  source: BacktestSourceData;
};

/** 每個標的、每個時間框架讀到的 K 線，以及每個標的的資金費率。 */
function SourceTables({ source }: SourceTablesProps) {
  return (
    <>
      <h4 className={`px-card ${HEADING}`}>K 線 Candles</h4>
      <DataTable
        columns={SERIES_COLUMNS}
        emptyMessage="資料來源沒有記錄任何 K 線。"
        getRowKey={(row) => row.key}
        label="使用的 K 線"
        minWidthClass="min-w-160"
        rows={listSourceSeries(source)}
        skeletonRowCount={SKELETON_ROW_COUNT}
      />
      <h4 className={`px-card ${HEADING}`}>資金費率 Funding rates</h4>
      <DataTable
        columns={FUNDING_COLUMNS}
        emptyMessage="資料來源沒有記錄任何資金費率。"
        getRowKey={(row) => row.symbol}
        label="使用的資金費率"
        minWidthClass="min-w-120"
        rows={listFundingRows(source)}
        skeletonRowCount={SKELETON_ROW_COUNT}
      />
    </>
  );
}

type SourceDataSectionProps = {
  job: Pick<BacktestDetail, "source_data" | "source_data_version">;
};

/**
 * 這次回測實際讀了哪些市場資料（`source_data`）與整批資料的檢查碼。
 * 還沒有開始讀資料的回測（等待中、一開始就失敗）沒有這一段，直接說沒有，不顯示任何數字。
 */
export function SourceDataSection({ job }: SourceDataSectionProps) {
  const source = job.source_data;

  return (
    <div className="flex min-w-0 flex-col gap-3 border-t border-rule pt-4 pb-2">
      <div className="flex flex-col gap-3 px-card">
        <h3 className={HEADING}>使用的資料 Data</h3>
        {source === null ? (
          <p className="pb-2 text-muted">
            這個回測還沒有記錄使用的資料：開始讀取市場資料之後才會有。
          </p>
        ) : (
          <>
            <FactList facts={listSourceFacts(source, job.source_data_version)} />
            <p className="text-small text-muted">{DATA_NOTE}</p>
          </>
        )}
      </div>
      {source !== null && <SourceTables source={source} />}
    </div>
  );
}
