"use client";

import { useQueryClient } from "@tanstack/react-query";

import { PageHeader } from "@/components/PageHeader";
import { RefreshButton } from "@/components/RefreshButton";
import { MEMORY_QUERY_KEYS, useDraftReflections } from "@/hooks/useMemory";
import { toResourceView, type ResourceView } from "@/lib/resourceView";

import { DraftsPanel } from "./DraftsPanel";
import { EpisodesPanel } from "./EpisodesPanel";
import { MemorySearch } from "./MemorySearch";

function describeDrafts(view: ResourceView<readonly unknown[]>): string {
  if (view.kind !== "ready") {
    return "過去每一次決定與後來的結果。";
  }
  return view.data.length === 0
    ? "沒有等待審核的反思。"
    : `有 ${view.data.length} 份反思等待審核。`;
}

/** 交易記憶：過去的決定、後來的結果，以及檢討得到的反思。 */
export function MemoryDashboard() {
  const queryClient = useQueryClient();
  const drafts = useDraftReflections();
  const draftsView = toResourceView(drafts, "keep");
  const refresh = () => void queryClient.invalidateQueries({ queryKey: MEMORY_QUERY_KEYS.all });

  return (
    <div className="flex flex-col gap-gutter">
      <PageHeader
        actions={<RefreshButton onClick={refresh} />}
        summary={describeDrafts(draftsView)}
        title="交易記憶 Memory"
      />
      <div className="grid grid-cols-1 items-start gap-gutter xl:grid-cols-12">
        <div className="min-w-0 xl:col-span-8">
          <EpisodesPanel />
        </div>
        <div className="flex min-w-0 flex-col gap-gutter xl:col-span-4">
          <DraftsPanel onRetry={() => void drafts.refetch()} view={draftsView} />
          <MemorySearch />
        </div>
      </div>
    </div>
  );
}
