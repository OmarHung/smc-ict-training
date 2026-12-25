"use client";

import type { ReactNode } from "react";

import { ErrorState } from "@/components/ErrorState";
import { StaleNotice } from "@/components/StaleNotice";
import { TimeRange } from "@/components/TimeRange";
import { useAnalysisRun } from "@/hooks/useAnalysisRuns";
import { EMPTY_VALUE, formatCount, formatUtcDateTime, shortRunId } from "@/lib/format";
import { toResourceView } from "@/lib/resourceView";
import type { AnalysisRun, AnalysisRunDetail as RunDetail } from "@/types/analysis";

import { renderAsOf, SUMMARY_FIELDS } from "./summaryFields";

const CONFIG_INDENT = 2;

type DetailItemProps = {
  label: string;
  children: ReactNode;
};

function DetailItem({ label, children }: DetailItemProps) {
  return (
    <div className="flex min-w-0 flex-col gap-1">
      <dt className="text-small text-muted">{label}</dt>
      <dd className="min-w-0 text-secondary">{children}</dd>
    </div>
  );
}

type DetailSectionProps = {
  title: string;
  children: ReactNode;
};

function DetailSection({ title, children }: DetailSectionProps) {
  return (
    <div className="flex flex-col gap-3">
      <h3 className="text-small font-medium text-ink">{title}</h3>
      {children}
    </div>
  );
}

const ITEM_GRID = "grid grid-cols-1 gap-x-8 gap-y-3 sm:grid-cols-2 xl:grid-cols-4";

function formatTime(value: string | null): string {
  return value === null ? EMPTY_VALUE : formatUtcDateTime(value);
}

/** 這次分析讀了哪些資料、什麼時候執行。 */
function DataItems({ detail }: { detail: RunDetail }) {
  const hasRange = detail.range_start !== null || detail.range_end !== null;

  return (
    <dl className={ITEM_GRID}>
      <DetailItem label="分析編號">
        <span className="figure break-all">{detail.id}</span>
      </DetailItem>
      <DetailItem label="指定範圍">
        {hasRange ? <TimeRange end={detail.range_end} start={detail.range_start} /> : "不限制"}
      </DetailItem>
      <DetailItem label="實際 K 線">
        <TimeRange end={detail.last_bar_time} start={detail.first_bar_time} />
      </DetailItem>
      <DetailItem label="嘗試次數">
        <span className="figure">{formatCount(detail.attempts)}</span>
      </DetailItem>
      <DetailItem label="開始執行">
        <span className="figure">{formatTime(detail.started_at)}</span>
      </DetailItem>
      <DetailItem label="結束">
        <span className="figure">{formatTime(detail.finished_at)}</span>
      </DetailItem>
      <DetailItem label="輸入檢查碼 SHA-256">
        <span className="figure break-all">{detail.input_checksum ?? EMPTY_VALUE}</span>
      </DetailItem>
    </dl>
  );
}

/** 分析結束時的狀態摘要；沒有完成的分析沒有摘要。 */
function SummaryItems({ detail }: { detail: RunDetail }) {
  if (detail.summary === null) {
    return (
      <p className="text-muted">
        {detail.status === "failed" ? "這次分析沒有完成，沒有摘要。" : "分析完成之後才有摘要。"}
      </p>
    );
  }
  const summary = detail.summary;

  return (
    <dl className={ITEM_GRID}>
      <DetailItem label="as_of">{renderAsOf(summary.as_of)}</DetailItem>
      {SUMMARY_FIELDS.map((field) => (
        <DetailItem key={field.id} label={field.header}>
          {field.render(summary)}
        </DetailItem>
      ))}
    </dl>
  );
}

function DetailBody({ detail }: { detail: RunDetail }) {
  return (
    <div className="flex flex-col gap-5 px-card pb-card">
      <DetailSection title="資料與執行 Data">
        <DataItems detail={detail} />
      </DetailSection>
      <DetailSection title="摘要 Summary">
        <SummaryItems detail={detail} />
      </DetailSection>
      <DetailSection title="規則設定 Config">
        <pre
          aria-label="這次分析使用的完整設定"
          className="figure max-h-96 overflow-auto rounded-chip bg-surface p-3 text-small text-secondary"
          tabIndex={0}
        >
          {JSON.stringify(detail.config, null, CONFIG_INDENT)}
        </pre>
      </DetailSection>
    </div>
  );
}

type AnalysisRunDetailProps = {
  /** 清單裡的那一筆；明細在展開時才向後端取得。 */
  run: AnalysisRun;
  /** 給展開按鈕的 `aria-controls` 用。 */
  id: string;
};

/** 單一分析的完整紀錄（`GET /analysis/runs/{id}`）：資料範圍、摘要，以及實際使用的完整設定。 */
export function AnalysisRunDetail({ run, id }: AnalysisRunDetailProps) {
  const query = useAnalysisRun(run);
  const view = toResourceView(query, "keep");

  return (
    <section
      aria-busy={view.kind === "loading"}
      aria-label={`分析 ${shortRunId(run.id)} 的完整紀錄`}
      className="rounded-chip bg-ground pt-4"
      id={id}
    >
      {view.kind === "loading" && (
        <p className="px-card pb-card text-muted" role="status">
          正在讀取這次分析的完整紀錄…
        </p>
      )}
      {view.kind === "error" && (
        <ErrorState
          error={view.error}
          lastSuccessAt={view.lastSuccessAt}
          onRetry={() => void query.refetch()}
          title="無法取得這次分析的完整紀錄"
        />
      )}
      {view.kind === "ready" && <DetailBody detail={view.data} />}
      {view.kind === "ready" && view.refreshError !== null && (
        <StaleNotice code={view.refreshError.code} />
      )}
    </section>
  );
}
