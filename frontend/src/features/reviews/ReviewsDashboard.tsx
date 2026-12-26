"use client";

import { useState } from "react";

import { PageHeader } from "@/components/PageHeader";
import { RefreshButton } from "@/components/RefreshButton";
import { LlmNotice } from "@/features/agents/LlmNotice";
import { useAgentOptions, useReviewSets } from "@/hooks/useAgents";
import { useBacktests } from "@/hooks/useBacktests";
import { toggleItem } from "@/lib/collections";
import { formatCount } from "@/lib/format";
import { toResourceView, type ResourceView } from "@/lib/resourceView";
import type { ReviewSet } from "@/types/agents";

import { ReviewComparisonCard } from "./ReviewComparisonCard";
import { ReviewForm } from "./ReviewForm";
import { ReviewsPanel } from "./ReviewsPanel";

const NO_REVIEWS: readonly ReviewSet[] = [];

function describeReviews(view: ResourceView<readonly ReviewSet[]>): string {
  if (view.kind === "loading") {
    return "正在讀取審查…";
  }
  if (view.kind === "error") {
    return "目前無法取得審查。";
  }
  const active = view.data.filter(({ status }) => status === "pending" || status === "running");
  return active.length === 0
    ? `共 ${formatCount(view.data.length)} 份審查。`
    : `有 ${active.length} 份審查正在進行。`;
}

/** LLM 審查：請 LLM 逐一判斷一段歷史裡的每個 Setup，並比較不同的做法。 */
export function ReviewsDashboard() {
  const query = useReviewSets();
  const optionsQuery = useAgentOptions();
  const backtestsQuery = useBacktests();
  const [selectedIds, setSelectedIds] = useState<readonly string[]>([]);

  const reviews = query.data ?? NO_REVIEWS;
  // 依勾選的先後；已經不在清單裡的不算
  const selected = selectedIds.flatMap((id) => reviews.find((review) => review.id === id) ?? []);
  const refresh = () => {
    void query.refetch();
    void optionsQuery.refetch();
    void backtestsQuery.refetch();
  };

  return (
    <div className="flex flex-col gap-gutter">
      <PageHeader
        actions={<RefreshButton onClick={refresh} />}
        summary={describeReviews(toResourceView(query, "keep"))}
        title="LLM 審查 Reviews"
      />
      <div className="grid grid-cols-1 items-start gap-gutter xl:grid-cols-12">
        <div className="flex min-w-0 flex-col gap-gutter xl:col-span-8">
          <ReviewsPanel
            onRetry={() => void query.refetch()}
            onToggle={(id) => setSelectedIds((current) => toggleItem(current, id))}
            selected={selected}
            view={toResourceView(query, "keep")}
          />
          {selected.length > 1 && <ReviewComparisonCard ids={selected.map(({ id }) => id)} />}
          <LlmNotice
            onRetry={() => void optionsQuery.refetch()}
            view={toResourceView(optionsQuery, "discard")}
          />
        </div>
        <ReviewForm
          backtestsView={toResourceView(backtestsQuery, "keep")}
          className="xl:col-span-4"
          optionsView={toResourceView(optionsQuery, "discard")}
          reviews={reviews}
        />
      </div>
    </div>
  );
}
