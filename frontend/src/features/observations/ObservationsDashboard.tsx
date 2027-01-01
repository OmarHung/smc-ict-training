"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";

import { DataTable, type DataTableColumn } from "@/components/DataTable";
import { LINK_CLASSES } from "@/components/linkClasses";
import { PageHeader } from "@/components/PageHeader";
import { RefreshButton } from "@/components/RefreshButton";
import { ResourceCard } from "@/components/ResourceCard";
import { Section } from "@/components/SectionNav";
import { StatusBadge } from "@/components/StatusBadge";
import { describePipeline } from "@/features/agents/agentLabels";
import { figureColumn, NameCell, renderFailure, timeColumn } from "@/features/agents/cells";
import { LlmNotice } from "@/features/agents/LlmNotice";
import { OutcomeCounts } from "@/features/agents/OutcomeCounts";
import { observationHref } from "@/features/agents/routes";
import { describeModel, formatUsd } from "@/features/agents/usage";
import { useAgentOptions, useObservations, useReviewSets } from "@/hooks/useAgents";
import { PAPER_IDLE_REFRESH_INTERVAL_MS, usePaperSessions } from "@/hooks/usePaperTrading";
import { toResourceView, type ResourceView } from "@/lib/resourceView";
import { AGENT_STATUS_PRESENTATION } from "@/lib/status";
import type { Observation } from "@/types/agents";

import { ObservationForm } from "./ObservationForm";

const SKELETON_ROW_COUNT = 2;

const COLUMNS: readonly DataTableColumn<Observation>[] = [
  {
    id: "name",
    header: "名稱",
    render: (item) => (
      <NameCell
        href={observationHref(item.id)}
        name={item.name}
        note={`${describePipeline(item.pipeline)} · ${describeModel(item)}`}
      />
    ),
  },
  {
    id: "status",
    header: "狀態",
    render: (item) => <StatusBadge {...AGENT_STATUS_PRESENTATION[item.status]} />,
  },
  {
    id: "outcomes",
    header: "結論",
    render: (item) =>
      item.status === "observing" && item.error_message === null && !item.setup_count ? (
        <span className="text-muted">等待首筆訊號</span>
      ) : (
        <OutcomeCounts counts={item.outcome_counts} />
      ),
  },
  figureColumn("cost", "估計費用", (item) => formatUsd(item.estimated_cost_usd)),
  timeColumn("created_at", "開始時間", (item) => item.created_at),
  {
    id: "open",
    header: "操作",
    align: "right",
    isPinned: true,
    render: (item) => (
      <Link
        aria-label={`查看旁觀 ${item.name}`}
        className={`whitespace-nowrap ${LINK_CLASSES}`}
        href={observationHref(item.id)}
      >
        查看旁觀
      </Link>
    ),
  },
];

function describeObservations(view: ResourceView<readonly Observation[]>): string {
  if (view.kind === "loading") {
    return "正在讀取旁觀…";
  }
  if (view.kind === "error") {
    return "目前無法取得旁觀。";
  }
  const active = view.data.filter(({ status }) => status === "observing").length;
  return active === 0 ? "目前沒有進行中的旁觀。" : `有 ${active} 份旁觀正在進行。`;
}

/**
 * 旁觀：模擬交易每出現一個新的 Setup，就請 LLM 判斷一次並存下來。判斷的當下沒有人知道結果，
 * 所以累積下來的紀錄可以誠實回答「聽 LLM 的，有沒有比全部照做好」。
 */
export function ObservationsDashboard() {
  const account = useSearchParams().get("account") || undefined;
  const query = useObservations();
  const optionsQuery = useAgentOptions();
  const reviewsQuery = useReviewSets();
  const sessionsQuery = usePaperSessions(PAPER_IDLE_REFRESH_INTERVAL_MS);
  const view = toResourceView(query, "keep");
  const refresh = () => {
    void query.refetch();
    void optionsQuery.refetch();
    void sessionsQuery.refetch();
  };

  return (
    <div className="flex flex-col gap-gutter">
      <PageHeader
        actions={<RefreshButton onClick={refresh} />}
        summary={describeObservations(view)}
        title="AI 旁觀模擬交易"
      />
      <div className="grid grid-cols-1 items-start gap-gutter xl:grid-cols-12">
        <div className="flex min-w-0 flex-col gap-gutter xl:col-span-8">
          <ResourceCard
            errorTitle="無法取得旁觀"
            onRetry={() => void query.refetch()}
            title="旁觀紀錄"
            view={view}
          >
            {(observations) => (
              <>
                <p className="px-card pb-4 text-secondary">
                  選「查看旁觀」即可看目前進度與逐筆判斷。AI 只記錄自己的判斷，模擬帳戶仍依原策略進出場。
                </p>
                <DataTable
                  columns={COLUMNS}
                  emptyMessage="還沒有任何旁觀。選一個進行中的模擬交易就可以開始。"
                  getRowKey={(item) => item.id}
                  label="旁觀紀錄"
                  minWidthClass="min-w-170"
                  renderDetail={renderFailure}
                  rows={observations}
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
        <div className="xl:col-span-4">
          <Section id="start-observation">
            <ObservationForm
              costRecords={[...(query.data ?? []), ...(reviewsQuery.data ?? [])]}
              initialAccountId={account}
              observations={query.data ?? []}
              optionsView={toResourceView(optionsQuery, "discard")}
              sessionsView={toResourceView(sessionsQuery, "keep")}
            />
          </Section>
        </div>
      </div>
    </div>
  );
}
