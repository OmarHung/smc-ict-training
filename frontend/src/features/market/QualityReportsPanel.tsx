"use client";

import { useState, type ReactNode } from "react";

import { DataTable, type DataTableColumn } from "@/components/DataTable";
import { ResourceCard } from "@/components/ResourceCard";
import { limitRows, RowLimitToggle } from "@/components/RowLimitToggle";
import { StatusBadge } from "@/components/StatusBadge";
import { TimeRange } from "@/components/TimeRange";
import { toggleMember } from "@/lib/collections";
import { EMPTY_VALUE, formatCount, formatUtcDateTime } from "@/lib/format";
import type { ResourceView } from "@/lib/resourceView";
import { QUALITY_STATUS_PRESENTATION } from "@/lib/status";
import type { QualityReport, QualityStatus } from "@/types/market";

import { QualityReportDetail } from "./QualityReportDetail";
import { countByQualityStatus, hasQualityDetail } from "./qualityReports";

/** 預設只列出最近的幾份報告，其餘的收在「顯示全部」後面。 */
const VISIBLE_REPORT_LIMIT = 8;
const SKELETON_ROW_COUNT = 5;

const STATUS_ORDER: readonly QualityStatus[] = ["fail", "warn", "pass"];

function detailId(report: QualityReport): string {
  return `quality-report-${report.id}`;
}

type ProblemCountProps = {
  count: number;
  /** 不是 0 的時候使用的顏色。 */
  tone: "text-warning" | "text-negative";
};

/** 缺漏、重複、不合理的筆數：0 是正常的結果，用較暗的顏色；有問題才上色。 */
function ProblemCount({ count, tone }: ProblemCountProps) {
  const color = count === 0 ? "text-muted" : tone;

  return <span className={`figure ${color}`}>{formatCount(count)}</span>;
}

function countColumn(
  id: string,
  header: string,
  render: (report: QualityReport) => ReactNode,
): DataTableColumn<QualityReport> {
  return { id, header, align: "right", render };
}

/** 明細以外的欄位，內容只跟報告本身有關。 */
const REPORT_COLUMNS: readonly DataTableColumn<QualityReport>[] = [
  {
    id: "checked_at",
    header: "檢查時間",
    render: (report) => (
      <span className="figure whitespace-nowrap text-secondary">
        {formatUtcDateTime(report.checked_at)}
      </span>
    ),
  },
  {
    id: "symbol",
    header: "標的",
    render: (report) => (
      <>
        <span className="figure whitespace-nowrap text-ink">{report.symbol}</span>
        <span className="figure block text-small text-muted">
          {report.timeframe ?? EMPTY_VALUE} · {report.exchange}
        </span>
      </>
    ),
  },
  {
    id: "status",
    header: "狀態",
    render: (report) => <StatusBadge {...QUALITY_STATUS_PRESENTATION[report.status]} />,
  },
  {
    id: "range",
    header: "檢查區間",
    render: (report) => <TimeRange end={report.range_end} start={report.range_start} />,
  },
  countColumn("expected", "應有", (report) => (
    <span className="figure text-secondary">{formatCount(report.expected_rows)}</span>
  )),
  countColumn("total", "實際", (report) => (
    <span className="figure text-ink">{formatCount(report.total_rows)}</span>
  )),
  countColumn("missing", "缺漏", (report) => (
    <ProblemCount count={report.missing_count} tone="text-warning" />
  )),
  countColumn("duplicate", "重複", (report) => (
    <ProblemCount count={report.duplicate_count} tone="text-warning" />
  )),
  countColumn("invalid", "不合理", (report) => (
    <ProblemCount count={report.invalid_count} tone="text-negative" />
  )),
  countColumn("unclosed", "未收盤", (report) => (
    <span className="figure text-secondary">{formatCount(report.unclosed_count)}</span>
  )),
];

/** 最後一欄的展開 / 收合按鈕；只有需要有人看的報告才有。 */
function buildDetailColumn(
  expanded: ReadonlySet<number>,
  onToggle: (reportId: number) => void,
): DataTableColumn<QualityReport> {
  return countColumn("detail", "明細", (report) => {
    if (!hasQualityDetail(report)) {
      return null;
    }
    const isExpanded = expanded.has(report.id);
    return (
      <button
        aria-controls={detailId(report)}
        aria-expanded={isExpanded}
        className="cursor-pointer whitespace-nowrap text-ink underline decoration-control underline-offset-4 hover:decoration-ink"
        onClick={() => onToggle(report.id)}
        type="button"
      >
        {isExpanded ? "收合" : "展開"}
      </button>
    );
  });
}

/** 標題列右側：各種狀態各有幾份，只列出數量不是 0 的。 */
function StatusCounts({ reports }: { reports: readonly QualityReport[] }) {
  const counts = countByQualityStatus(reports);

  return (
    <ul className="flex flex-wrap justify-end gap-x-3 gap-y-1 text-small text-muted">
      {STATUS_ORDER.filter((status) => counts[status] > 0).map((status) => (
        <li className="whitespace-nowrap" key={status}>
          {QUALITY_STATUS_PRESENTATION[status].label}{" "}
          <span className="figure text-ink">{formatCount(counts[status])}</span>
        </li>
      ))}
    </ul>
  );
}

type QualityReportsPanelProps = {
  view: ResourceView<readonly QualityReport[]>;
  onRetry: () => void;
  className?: string;
};

/**
 * 資料品質報告：每次同步之後，後端檢查資料庫裡實際存下來的 K 線。
 * 警告與失敗的報告可以展開，看缺漏的區段與問題明細。
 */
export function QualityReportsPanel({ view, onRetry, className }: QualityReportsPanelProps) {
  const [expanded, setExpanded] = useState<ReadonlySet<number>>(new Set());
  const [isShowingAll, setIsShowingAll] = useState(false);

  const handleToggle = (reportId: number) =>
    setExpanded((current) => toggleMember(current, reportId));
  const columns = [...REPORT_COLUMNS, buildDetailColumn(expanded, handleToggle)];

  return (
    <ResourceCard
      aside={(reports) => reports.length > 0 && <StatusCounts reports={reports} />}
      className={className}
      errorTitle="無法取得資料品質報告"
      onRetry={onRetry}
      title="資料品質 Quality"
      view={view}
    >
      {(reports) => (
        <>
          <DataTable
            columns={columns}
            emptyMessage="還沒有資料品質報告。同步工作完成之後會產生一份。"
            getRowKey={(report) => String(report.id)}
            label="資料品質報告"
            minWidthClass="min-w-240"
            renderDetail={(report) =>
              expanded.has(report.id) ? (
                <QualityReportDetail id={detailId(report)} report={report} />
              ) : null
            }
            rows={reports === null ? null : limitRows(reports, VISIBLE_REPORT_LIMIT, isShowingAll)}
            skeletonRowCount={SKELETON_ROW_COUNT}
          />
          {reports !== null && (
            <RowLimitToggle
              isShowingAll={isShowingAll}
              limit={VISIBLE_REPORT_LIMIT}
              onToggle={() => setIsShowingAll((current) => !current)}
              total={reports.length}
            />
          )}
        </>
      )}
    </ResourceCard>
  );
}
