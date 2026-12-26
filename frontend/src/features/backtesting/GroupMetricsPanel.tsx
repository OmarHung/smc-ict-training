"use client";

import { useState } from "react";

import { ChoiceField } from "@/components/ChoiceField";
import { DataTable } from "@/components/DataTable";
import { ResourceCard } from "@/components/ResourceCard";
import { useBacktestGroupMetrics } from "@/hooks/useBacktests";
import { toResourceView } from "@/lib/resourceView";
import type { BacktestResult, GroupMetric } from "@/types/backtest";

import { describeDimension } from "./backtestLabels";
import { GROUP_METRIC_COLUMNS, SMALL_SAMPLE_LABEL } from "./groupMetricColumns";
import {
  hasSmallSample,
  listDimensions,
  resolveDimension,
  selectGroups,
  SESSION_DIMENSION,
  SMALL_SAMPLE_TRADES,
} from "./groupMetricRows";
import { CostNotice, InSampleMark } from "./HonestyNotices";

const SKELETON_ROW_COUNT = 4;

const SMALL_SAMPLE_NOTE = `標示「${SMALL_SAMPLE_LABEL}」的分組交易不到 ${SMALL_SAMPLE_TRADES} 筆：統計量的不確定性很大，不能單看那一組的數字下結論。`;

const SESSION_NOTE = "一筆交易可以屬於多個時段，所以各組的筆數加起來可能超過總筆數。";

const SCOPE_NOTE =
  "分組績效是每個策略各自的統計，沒有另外計算信賴區間來比較模型在某個分組有沒有改善。";

/** 表格上方一律看得到的說明：扣了哪些成本，以及這個策略的績效是不是高估的。 */
function GroupNotes({ result }: { result: BacktestResult }) {
  return (
    <div className="flex flex-col items-start gap-2 px-card pb-4">
      <CostNotice costsIncluded={result.costs_included} />
      <InSampleMark result={result} />
    </div>
  );
}

type DimensionFieldProps = {
  available: readonly string[];
  /** 目前顯示的維度；沒有任何維度可以選時為 null。 */
  selected: string | null;
  onChange: (dimension: string) => void;
};

/**
 * 切換維度。可以選的維度還不知道（還在載入、後端的選項也沒有回來）時沒有選中的維度，
 * 這時不顯示。
 */
function DimensionField({ available, selected, onChange }: DimensionFieldProps) {
  if (selected === null) {
    return null;
  }
  return (
    <ChoiceField
      legend="維度 Dimension"
      name="group-metric-dimension"
      onChange={onChange}
      options={available.map((dimension) => ({
        value: dimension,
        label: describeDimension(dimension),
      }))}
      selected={[selected]}
      type="radio"
    />
  );
}

type GroupTableProps = {
  /** 目前維度底下的各組；還在載入時為 null。 */
  rows: readonly GroupMetric[] | null;
  dimension: string | null;
};

/** 這個維度的說明與表格。 */
function GroupTable({ rows, dimension }: GroupTableProps) {
  return (
    <>
      <div className="flex flex-col gap-1 px-card pb-3 text-small text-muted">
        {rows !== null && hasSmallSample(rows) && <p>{SMALL_SAMPLE_NOTE}</p>}
        {dimension === SESSION_DIMENSION && <p>{SESSION_NOTE}</p>}
      </div>
      <DataTable
        columns={GROUP_METRIC_COLUMNS}
        emptyMessage="這個維度沒有任何交易。"
        getRowKey={(group) => `${group.dimension}:${group.key}`}
        label="分組績效"
        minWidthClass="min-w-360"
        rows={rows}
        skeletonRowCount={SKELETON_ROW_COUNT}
      />
      <p className="px-card pt-2 pb-card text-small text-muted">{SCOPE_NOTE}</p>
    </>
  );
}

type GroupMetricsPanelProps = {
  jobId: string;
  /** 要看的那個策略。 */
  result: BacktestResult;
  /** 可以切換的維度與順序（`GET /backtests/options` 的 `dimensions`）；還不知道時為 null。 */
  dimensions: readonly string[] | null;
};

/**
 * 一個策略依方向、標的、Setup 定義、交易時段、趨勢、波動、月份與出場原因分組的績效
 * （`GET /backtests/{id}/metrics`）。所有維度一次取回，切換維度不必再向後端要資料。
 * 交易不到 30 筆的分組標示「樣本太少」。
 */
export function GroupMetricsPanel({ jobId, result, dimensions }: GroupMetricsPanelProps) {
  // 使用者選的維度；還沒有選的時候是 null，顯示預設的那一個。
  const [chosen, setChosen] = useState<string | null>(null);
  const query = useBacktestGroupMetrics(jobId, result.variant);

  return (
    <ResourceCard
      errorTitle="無法取得分組績效"
      onRetry={() => void query.refetch()}
      title="分組績效 Group Metrics"
      view={toResourceView(query, "keep")}
    >
      {(groups) => {
        if (groups !== null && groups.length === 0) {
          return (
            <p className="px-card pb-card text-muted">
              {result.trade_count === 0
                ? "這個策略沒有任何交易，沒有分組績效。"
                : "後端沒有回報這個策略的分組績效。"}
            </p>
          );
        }
        const available = listDimensions(dimensions, groups ?? []);
        const selected = resolveDimension(chosen, available);
        return (
          <>
            <GroupNotes result={result} />
            <div className="px-card pb-4">
              <DimensionField available={available} onChange={setChosen} selected={selected} />
            </div>
            <GroupTable
              dimension={selected}
              rows={groups === null ? null : selectGroups(groups, selected)}
            />
          </>
        );
      }}
    </ResourceCard>
  );
}
