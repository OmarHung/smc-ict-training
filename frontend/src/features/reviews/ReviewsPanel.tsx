"use client";

import { useState } from "react";

import { DataTable, type DataTableColumn } from "@/components/DataTable";
import { ResourceCard } from "@/components/ResourceCard";
import { limitRows, RowLimitToggle } from "@/components/RowLimitToggle";
import { StatusBadge } from "@/components/StatusBadge";
import { describePipeline } from "@/features/agents/agentLabels";
import { figureColumn, NameCell, renderFailure, timeColumn } from "@/features/agents/cells";
import { OutcomeCounts } from "@/features/agents/OutcomeCounts";
import { reviewHref } from "@/features/agents/routes";
import { describeModel, formatUsd } from "@/features/agents/usage";
import type { ResourceView } from "@/lib/resourceView";
import { AGENT_STATUS_PRESENTATION } from "@/lib/status";
import type { ReviewSet } from "@/types/agents";

const VISIBLE_LIMIT = 10;
const SKELETON_ROW_COUNT = 3;
/** 後端一次最多比較幾份（review_compare.MAX_COMPARED）。 */
export const MAX_COMPARED = 6;

const COLUMNS: readonly DataTableColumn<ReviewSet>[] = [
  {
    id: "name",
    header: "名稱",
    render: (review) => (
      <NameCell
        href={reviewHref(review.id)}
        name={review.name}
        note={`${describePipeline(review.pipeline)} · ${describeModel(review)}`}
      />
    ),
  },
  {
    id: "status",
    header: "狀態",
    render: (review) => <StatusBadge {...AGENT_STATUS_PRESENTATION[review.status]} />,
  },
  {
    id: "outcomes",
    header: "結論",
    render: (review) => <OutcomeCounts counts={review.outcome_counts} />,
  },
  figureColumn("cost", "估計費用", (review) => formatUsd(review.estimated_cost_usd)),
  timeColumn("created_at", "建立時間", (review) => review.created_at),
];

/**
 * 這一份現在能不能加入比較：要已經完成、與已經選的是同一份回測設定，而且還沒有選滿。
 * 後端會再檢查一次；這裡先擋掉一定會被拒絕的。
 */
export function canCompare(review: ReviewSet, selected: readonly ReviewSet[]): boolean {
  if (review.status !== "succeeded") {
    return false;
  }
  const [first] = selected;
  return (
    first === undefined ||
    (first.spec_fingerprint === review.spec_fingerprint && selected.length < MAX_COMPARED)
  );
}

function buildCompareColumn(
  selected: readonly ReviewSet[],
  onToggle: (id: string) => void,
): DataTableColumn<ReviewSet> {
  return {
    id: "compare",
    header: "比較",
    align: "right",
    isPinned: true,
    render: (review) => {
      const isSelected = selected.some(({ id }) => id === review.id);
      return (
        <input
          aria-label={`比較 ${review.name}`}
          checked={isSelected}
          className="size-4 cursor-pointer accent-accent disabled:cursor-not-allowed"
          disabled={!isSelected && !canCompare(review, selected)}
          onChange={() => onToggle(review.id)}
          type="checkbox"
        />
      );
    },
  };
}

type ReviewsPanelProps = {
  view: ResourceView<readonly ReviewSet[]>;
  /** 勾選要比較的審查，依勾選的先後；第一份是比較的基準。 */
  selected: readonly ReviewSet[];
  onToggle: (id: string) => void;
  onRetry: () => void;
};

/** 審查清單。勾選兩份以上、回測設定相同的，下方就會出現比較。 */
export function ReviewsPanel({ view, selected, onToggle, onRetry }: ReviewsPanelProps) {
  const [isShowingAll, setIsShowingAll] = useState(false);

  return (
    <ResourceCard errorTitle="無法取得審查" onRetry={onRetry} title="審查紀錄" view={view}>
      {(reviews) => (
        <>
          <p className="px-card pb-4 text-secondary">
            LLM 逐一判斷一個回測裡的每個
            Setup。勾選兩份以上（回測設定要相同）可以在下方比較，第一個勾的是基準。
          </p>
          <DataTable
            columns={[...COLUMNS, buildCompareColumn(selected, onToggle)]}
            emptyMessage="還沒有任何審查。選一個已經完成的回測就可以開始。"
            getRowKey={(review) => review.id}
            label="審查紀錄"
            minWidthClass="min-w-170"
            renderDetail={renderFailure}
            rows={reviews === null ? null : limitRows(reviews, VISIBLE_LIMIT, isShowingAll)}
            skeletonRowCount={SKELETON_ROW_COUNT}
          />
          {reviews !== null && (
            <RowLimitToggle
              isShowingAll={isShowingAll}
              limit={VISIBLE_LIMIT}
              onToggle={() => setIsShowingAll((current) => !current)}
              total={reviews.length}
            />
          )}
        </>
      )}
    </ResourceCard>
  );
}
