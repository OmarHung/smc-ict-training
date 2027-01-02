"use client";

import { DataTable, type DataTableColumn } from "@/components/DataTable";
import { PageHeader } from "@/components/PageHeader";
import { RefreshButton } from "@/components/RefreshButton";
import { ResourceCard } from "@/components/ResourceCard";
import { StatusBadge } from "@/components/StatusBadge";
import { figureColumn, NameCell, renderFailure, timeColumn } from "@/features/agents/cells";
import { useExperiments, useResearchCatalog } from "@/hooks/useResearch";
import { formatCount } from "@/lib/format";
import { toResourceView } from "@/lib/resourceView";
import type { Experiment, ResearchCatalog } from "@/types/research";

import { HoldoutCard } from "./HoldoutCard";
import { ProposalsCard } from "./ProposalsCard";
import { ResearchForm } from "./ResearchForm";
import { describePattern, experimentHref, presentExperiment } from "./researchLabels";

const SKELETON_ROW_COUNT = 2;

function listColumns(catalog: ResearchCatalog | undefined): readonly DataTableColumn<Experiment>[] {
  return [
    {
      id: "name",
      header: "名稱",
      render: (item) => (
        <NameCell
          href={experimentHref(item.id)}
          name={item.name}
          note={`${item.timeframe} · ${describePattern(item.pattern, catalog)}`}
        />
      ),
    },
    {
      id: "result",
      header: "結果",
      render: (item) => <StatusBadge {...presentExperiment(item)} />,
    },
    figureColumn("trials", "條件組數", (item) => formatCount(item.trial_count)),
    timeColumn("created_at", "登記時間", (item) => item.created_at),
  ];
}

function describeTrials(catalog: ResearchCatalog | undefined): string {
  if (catalog === undefined) {
    return "找出型態在什麼條件下比較準。";
  }
  const waiting =
    catalog.reserved_trials === 0 ? "" : `另有 ${catalog.reserved_trials} 組已登記，等新行情。`;
  return `已經試過 ${catalog.used_trials} 組條件，上限 ${catalog.policy.max_trials} 組。${waiting}`;
}

/** 策略研究：先登記假設與條件，再看型態在那些條件下是不是真的比較準。 */
export function ResearchDashboard() {
  const catalogQuery = useResearchCatalog();
  const query = useExperiments();
  const catalog = catalogQuery.data;
  const refresh = () => {
    void query.refetch();
    void catalogQuery.refetch();
  };

  return (
    <div className="flex flex-col gap-gutter">
      <PageHeader
        actions={<RefreshButton onClick={refresh} />}
        summary={describeTrials(catalog)}
        title="策略研究 Research"
      />
      <div className="grid grid-cols-1 items-start gap-gutter xl:grid-cols-12">
        <div className="flex min-w-0 flex-col gap-gutter xl:col-span-8">
          <ResourceCard
            errorTitle="無法取得實驗"
            onRetry={() => void query.refetch()}
            title="實驗"
            view={toResourceView(query, "keep")}
          >
            {(experiments) => (
              <>
                <p className="px-card pb-4 text-secondary">
                  檢查型態在什麼條件下比較準：要比隨機時刻好，也要比不符合條件的同一種型態好，而且大多數年份都有效。用的是已經看過的行情，所以通過只代表值得送去驗收。
                </p>
                <DataTable
                  columns={listColumns(catalog)}
                  emptyMessage="還沒有任何實驗。"
                  getRowKey={(item) => item.id}
                  label="實驗"
                  minWidthClass="min-w-150"
                  renderDetail={renderFailure}
                  rows={experiments}
                  skeletonRowCount={SKELETON_ROW_COUNT}
                />
              </>
            )}
          </ResourceCard>
          <ProposalsCard catalog={catalog} />
          <HoldoutCard catalog={catalog} experiments={query.data ?? []} />
        </div>
        <ResourceCard
          className="xl:col-span-4"
          errorTitle="無法取得可以研究的條件"
          onRetry={() => void catalogQuery.refetch()}
          title="登記實驗"
          view={toResourceView(catalogQuery, "keep")}
        >
          {(data) =>
            data === null ? (
              <p className="px-card pb-card text-muted">正在讀取…</p>
            ) : (
              <ResearchForm catalog={data} />
            )
          }
        </ResourceCard>
      </div>
    </div>
  );
}
