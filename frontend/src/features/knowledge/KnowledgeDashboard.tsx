"use client";

import { DataTable, type DataTableColumn } from "@/components/DataTable";
import { PageHeader } from "@/components/PageHeader";
import { RefreshButton } from "@/components/RefreshButton";
import { ResourceCard } from "@/components/ResourceCard";
import { StatusBadge } from "@/components/StatusBadge";
import { NameCell, textCell, timeColumn } from "@/features/agents/cells";
import { knowledgeHref } from "@/features/agents/routes";
import { useKnowledgeSources } from "@/hooks/useKnowledge";
import { formatCount } from "@/lib/format";
import { toResourceView, type ResourceView } from "@/lib/resourceView";
import { KNOWLEDGE_STATUS_PRESENTATION } from "@/lib/status";
import type { KnowledgeSource } from "@/types/knowledge";

import { KnowledgeForm } from "./KnowledgeForm";
import { describeUses } from "./knowledgeLabels";
import { KnowledgeSearch } from "./KnowledgeSearch";

const SKELETON_ROW_COUNT = 2;

const COLUMNS: readonly DataTableColumn<KnowledgeSource>[] = [
  {
    id: "title",
    header: "來源",
    render: (source) => (
      <NameCell
        href={knowledgeHref(source.id)}
        name={source.title}
        note={`${source.slug} ${source.version} · ${source.author}`}
      />
    ),
  },
  {
    id: "status",
    header: "狀態",
    render: (source) => <StatusBadge {...KNOWLEDGE_STATUS_PRESENTATION[source.status]} />,
  },
  { id: "uses", header: "用途", render: (source) => textCell(describeUses(source.permitted_uses)) },
  timeColumn("created_at", "匯入時間", (source) => source.created_at),
];

function renderFindings(source: KnowledgeSource) {
  return source.status === "pending" && source.findings.length > 0 ? (
    <p className="text-small text-warning">匯入時清理掉了一些東西，核准之前請仔細看過內容。</p>
  ) : null;
}

function describeSources(view: ResourceView<readonly KnowledgeSource[]>): string {
  if (view.kind === "loading") {
    return "正在讀取來源…";
  }
  if (view.kind === "error") {
    return "目前無法取得來源。";
  }
  const pending = view.data.filter(({ status }) => status === "pending").length;
  const approved = view.data.filter(({ status }) => status === "approved").length;
  return `${formatCount(approved)} 份已核准、${formatCount(pending)} 份等待審核。`;
}

/** 知識庫：Agent 可以引用的內容。沒有核准的內容檢索不到。 */
export function KnowledgeDashboard() {
  const query = useKnowledgeSources();
  const view = toResourceView(query, "keep");

  return (
    <div className="flex flex-col gap-gutter">
      <PageHeader
        actions={<RefreshButton onClick={() => void query.refetch()} />}
        summary={describeSources(view)}
        title="知識庫 Knowledge"
      />
      <div className="grid grid-cols-1 items-start gap-gutter xl:grid-cols-12">
        <div className="flex min-w-0 flex-col gap-gutter xl:col-span-8">
          <ResourceCard
            errorTitle="無法取得來源"
            onRetry={() => void query.refetch()}
            title="來源"
            view={view}
          >
            {(sources) => (
              <>
                <p className="px-card pb-4 text-secondary">
                  LLM 判斷時可以查閱與引用的文件。匯入之後要核准，Agent 才讀得到。
                </p>
                <DataTable
                  columns={COLUMNS}
                  emptyMessage="還沒有任何來源。"
                  getRowKey={(source) => source.id}
                  label="知識來源"
                  minWidthClass="min-w-160"
                  renderDetail={renderFindings}
                  rows={sources}
                  skeletonRowCount={SKELETON_ROW_COUNT}
                />
              </>
            )}
          </ResourceCard>
          <KnowledgeSearch />
        </div>
        <KnowledgeForm className="xl:col-span-4" />
      </div>
    </div>
  );
}
