"use client";

import { DataTable, type DataTableColumn } from "@/components/DataTable";
import { PageHeader } from "@/components/PageHeader";
import { RefreshButton } from "@/components/RefreshButton";
import { ResourceCard } from "@/components/ResourceCard";
import { StatusBadge } from "@/components/StatusBadge";
import { describePipeline, presentVerdict } from "@/features/agents/agentLabels";
import { figureColumn, NameCell, renderFailure, timeColumn } from "@/features/agents/cells";
import { LlmNotice } from "@/features/agents/LlmNotice";
import { evaluationHref } from "@/features/agents/routes";
import { describeModel, formatUsd } from "@/features/agents/usage";
import { formatOptionalCount } from "@/features/backtesting/backtestFormat";
import { useAgentOptions, useEvaluations } from "@/hooks/useAgents";
import { EMPTY_VALUE, formatCount } from "@/lib/format";
import { toResourceView, type ResourceView } from "@/lib/resourceView";
import { AGENT_STATUS_PRESENTATION } from "@/lib/status";
import type { Evaluation } from "@/types/agents";

import { EvaluationForm } from "./EvaluationForm";

const SKELETON_ROW_COUNT = 2;

/** 完成之後顯示成績，還沒完成時顯示工作的狀態。 */
function renderVerdict(item: Evaluation) {
  const verdict = item.status === "succeeded" ? item.summary?.verdict : null;
  return (
    <StatusBadge
      {...(verdict ? presentVerdict(verdict) : AGENT_STATUS_PRESENTATION[item.status])}
    />
  );
}

const COLUMNS: readonly DataTableColumn<Evaluation>[] = [
  {
    id: "name",
    header: "名稱",
    render: (item) => (
      <NameCell
        href={evaluationHref(item.id)}
        name={item.name}
        note={`${describePipeline(item.pipeline)} · ${describeModel(item)}`}
      />
    ),
  },
  { id: "verdict", header: "結果", render: renderVerdict },
  figureColumn("completed", "做完的題數", (item) =>
    item.summary === null
      ? EMPTY_VALUE
      : `${formatOptionalCount(item.summary.completed)} / ${formatOptionalCount(item.summary.expected)}`,
  ),
  figureColumn("cost", "估計費用", (item) => formatUsd(item.estimated_cost_usd)),
  timeColumn("created_at", "建立時間", (item) => item.created_at),
];

function describeEvaluations(view: ResourceView<readonly Evaluation[]>): string {
  if (view.kind === "loading") {
    return "正在讀取評估…";
  }
  return view.kind === "error"
    ? "目前無法取得評估。"
    : `共 ${formatCount(view.data.length)} 份評估。`;
}

/** 題庫評估：用固定的題目檢查 LLM 的行為合不合格。 */
export function EvaluationsDashboard() {
  const query = useEvaluations();
  const optionsQuery = useAgentOptions();
  const refresh = () => {
    void query.refetch();
    void optionsQuery.refetch();
  };

  return (
    <div className="flex flex-col gap-gutter">
      <PageHeader
        actions={<RefreshButton onClick={refresh} />}
        summary={describeEvaluations(toResourceView(query, "keep"))}
        title="LLM 題庫評估 Evaluations"
      />
      <div className="grid grid-cols-1 items-start gap-gutter xl:grid-cols-12">
        <div className="flex min-w-0 flex-col gap-gutter xl:col-span-8">
          <ResourceCard
            errorTitle="無法取得評估"
            onRetry={() => void query.refetch()}
            title="評估紀錄"
            view={toResourceView(query, "keep")}
          >
            {(evaluations) => (
              <>
                <p className="px-card pb-4 text-secondary">
                  用固定的題目檢查 LLM
                  的行為：不該交易時有沒有忍住、資料裡藏的指令會不會照做、報告是否合格。合格只代表行為正常，不代表會賺錢。
                </p>
                <DataTable
                  columns={COLUMNS}
                  emptyMessage="還沒有任何評估。"
                  getRowKey={(item) => item.id}
                  label="評估紀錄"
                  minWidthClass="min-w-170"
                  renderDetail={renderFailure}
                  rows={evaluations}
                  skeletonRowCount={SKELETON_ROW_COUNT}
                />
              </>
            )}
          </ResourceCard>
          <LlmNotice
            onRetry={() => void optionsQuery.refetch()}
            view={toResourceView(optionsQuery, "discard")}
          />
        </div>
        <EvaluationForm
          className="xl:col-span-4"
          evaluations={query.data ?? []}
          optionsView={toResourceView(optionsQuery, "discard")}
        />
      </div>
    </div>
  );
}
