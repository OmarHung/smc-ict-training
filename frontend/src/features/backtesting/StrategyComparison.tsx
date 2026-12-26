import type { ReactNode } from "react";

import { Card } from "@/components/Card";
import { DataTable, type DataTableColumn } from "@/components/DataTable";
import { StatusBadge } from "@/components/StatusBadge";
import { EMPTY_VALUE } from "@/lib/format";
import type { BacktestResult } from "@/types/backtest";

import { buildComparisonRows, type ComparisonRow, hasKnownSeenStart } from "./comparisonRows";
import { CostNotice, InSampleMark, StrategyVerdict, WarningList } from "./HonestyNotices";
import { STRATEGY_COLUMNS } from "./strategyColumns";

const SKELETON_ROW_COUNT = 2;

const LIFT_NOTE =
  "挑選的提升（selection lift）：在純規則策略的交易裡，被模型留下的那些的平均淨 R，減掉全部交易的平均淨 R，附 95% 信賴區間。兩邊用的是同一次純規則回測的結果，差別只來自模型挑了哪些；區間跨過 0 就看不出模型的挑選有沒有用。";

const SELECTION_NOTE =
  "模型的挑選：「留下」與「濾掉」是純規則策略的交易裡，模型分數達到、沒有達到門檻的筆數；「新增」是加上模型的那一次回測交易到、而純規則策略沒有交易的 Setup。加上模型之後帳戶走的是另一條路（部位大小、風險限制、同一個商品已經有部位），模型核准的 Setup 也可能沒有交易到，所以「留下」加「新增」不一定等於這個策略的交易筆數。";

const VERDICT_NOTE =
  "結論只根據樣本外的期間；樣本內是模型在訓練、校準或挑選門檻時看過答案的期間，那裡的表現不代表任何事。在同一段資料上反覆嘗試到好看為止，不是證據。";

const PERIODS_NOTE =
  "樣本外有兩段：模型的測試段開始之後成立的 Setup，以及模型看過的期間開始之前成立的 Setup。後者是往回測：模型是用它之後的資料訓練的，實際使用時不會有這種模型；它回答的是模型學到的規律換一段期間還成不成立，不是當時照著做會怎樣。";

function figure(text: string): ReactNode {
  return <span className="figure whitespace-nowrap text-ink">{text}</span>;
}

/** 策略的名稱；包含樣本內的交易時，標記緊跟在名稱下面。 */
function renderStrategy({ result }: ComparisonRow): ReactNode {
  return (
    <span className="flex flex-col items-start gap-1">
      <span className="text-ink">{result.label}</span>
      <InSampleMark result={result} />
    </span>
  );
}

/** 整段回測的結論；後端沒有附上比較時顯示破折號，不替它下結論。 */
function renderOverallVerdict({ overallVerdict }: ComparisonRow): ReactNode {
  return overallVerdict === null ? (
    <span className="text-muted">{EMPTY_VALUE}</span>
  ) : (
    <StatusBadge {...overallVerdict} />
  );
}

const COMPARISON_COLUMNS: readonly DataTableColumn<ComparisonRow>[] = [
  { id: "strategy", header: "策略", render: renderStrategy },
  {
    id: "verdict",
    header: "結論（只看樣本外）",
    render: ({ result }) => <StrategyVerdict result={result} />,
  },
  {
    id: "out_of_sample_lift",
    header: "樣本外的挑選提升（95% 區間）",
    render: (row) => figure(row.outOfSampleLift),
  },
  {
    id: "out_of_sample_counts",
    header: "樣本外：模型的挑選",
    render: (row) => figure(row.outOfSampleCounts),
  },
  {
    id: "overall_counts",
    header: "整段：模型的挑選",
    render: (row) => figure(row.overallCounts),
  },
  { id: "overall_verdict", header: "整段的結論", render: renderOverallVerdict },
  {
    id: "in_sample",
    header: "樣本內 / 全部筆數",
    align: "right",
    render: (row) => figure(row.inSampleShare),
  },
  {
    id: "seen_period",
    header: "模型看過的期間",
    render: (row) => figure(row.seenPeriod),
  },
];

/** 一個策略自己的提醒，緊接在它那一列的績效數字下面；沒有提醒就不佔一列。 */
function renderStrategyWarnings(result: BacktestResult): ReactNode {
  const warnings = result.metrics.warnings ?? [];
  return warnings.length === 0 ? null : (
    <WarningList title={`${result.label} 的提醒`} warnings={warnings} />
  );
}

type ResultsProps = {
  results: readonly BacktestResult[];
};

/** AI 策略與基準的比較；這個回測只有純規則策略時直接說沒有可以比較的。 */
function AiComparison({ results }: ResultsProps) {
  const rows = buildComparisonRows(results);

  return (
    <div className="flex min-w-0 flex-col gap-3 border-t border-rule pt-4">
      <div className="flex flex-col gap-2 px-card">
        <h3 className="text-small font-medium text-ink">AI 過濾與基準的比較</h3>
        <p className="text-small text-muted">{LIFT_NOTE}</p>
        <p className="text-small text-muted">{SELECTION_NOTE}</p>
        <p className="text-small text-muted">{VERDICT_NOTE}</p>
        {hasKnownSeenStart(results) ? (
          <p className="text-small text-muted">{PERIODS_NOTE}</p>
        ) : null}
      </div>
      <DataTable
        columns={COMPARISON_COLUMNS}
        emptyMessage="這個回測只有純規則策略，沒有 AI 策略可以和基準比較。"
        getRowKey={(row) => row.result.variant}
        label="AI 過濾與基準的比較"
        minWidthClass="min-w-320"
        rows={rows}
        skeletonRowCount={SKELETON_ROW_COUNT}
      />
    </div>
  );
}

/**
 * 策略比較：基準與每個 AI 策略的績效並排，下面是每個 AI 策略與基準的比較。
 * 績效都已扣除交易成本；每個策略自己的提醒直接列在它那一列下面，不收合。
 * 結論只用後端的 `verdict`（只根據樣本外），這裡不從數字的大小推論誰比較好。
 */
export function StrategyComparison({ results }: ResultsProps) {
  const areCostsIncluded = results.every((result) => result.costs_included);

  return (
    <Card title="策略比較 Comparison">
      <div className="px-card pb-3">
        <CostNotice costsIncluded={areCostsIncluded} />
      </div>
      <DataTable<BacktestResult>
        columns={STRATEGY_COLUMNS}
        emptyMessage="這個回測沒有任何策略的結果。"
        getRowKey={(result) => result.variant}
        label="各策略的績效"
        minWidthClass="min-w-280"
        renderDetail={renderStrategyWarnings}
        rows={results}
        skeletonRowCount={SKELETON_ROW_COUNT}
      />
      <AiComparison results={results} />
    </Card>
  );
}
