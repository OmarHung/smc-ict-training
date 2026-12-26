import Link from "next/link";

import { DataTable, type DataTableColumn } from "@/components/DataTable";
import { LINK_CLASSES } from "@/components/linkClasses";
import { ResourceCard } from "@/components/ResourceCard";
import { figureColumn, textCell, timeColumn } from "@/features/agents/cells";
import { episodeHref } from "@/features/agents/routes";
import { describeModel, formatUsd } from "@/features/agents/usage";
import type { ResourceView } from "@/lib/resourceView";
import type { MemoryReflection } from "@/types/memory";

const COLUMNS: readonly DataTableColumn<MemoryReflection>[] = [
  timeColumn("created_at", "建立時間", (reflection) => reflection.created_at),
  { id: "model", header: "LLM", render: (reflection) => textCell(describeModel(reflection)) },
  figureColumn("cost", "估計費用", (reflection) => formatUsd(reflection.estimated_cost_usd)),
  {
    id: "open",
    header: "案例",
    align: "right",
    isPinned: true,
    render: (reflection) => (
      <Link className={LINK_CLASSES} href={episodeHref(reflection.episode_id)}>
        前往審核
      </Link>
    ),
  },
];

type DraftsPanelProps = {
  view: ResourceView<readonly MemoryReflection[]>;
  onRetry: () => void;
};

/** 等待審核的反思。沒有核准的反思不會被檢索到。 */
export function DraftsPanel({ view, onRetry }: DraftsPanelProps) {
  return (
    <ResourceCard errorTitle="無法取得反思" onRetry={onRetry} title="等待審核的反思" view={view}>
      {(drafts) => (
        <DataTable
          columns={COLUMNS}
          emptyMessage="沒有等待審核的反思。"
          getRowKey={(reflection) => reflection.id}
          label="等待審核的反思"
          minWidthClass="min-w-140"
          rows={drafts}
          skeletonRowCount={1}
        />
      )}
    </ResourceCard>
  );
}
