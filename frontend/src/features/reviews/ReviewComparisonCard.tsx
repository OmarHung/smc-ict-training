"use client";

import { DataTable, type DataTableColumn } from "@/components/DataTable";
import { DetailSection } from "@/components/DetailList";
import { ResourceCard } from "@/components/ResourceCard";
import { describeCondition } from "@/features/agents/agentLabels";
import { figureCell, figureColumn } from "@/features/agents/cells";
import { NoteList } from "@/features/agents/NoteList";
import { TradingComparisonTable } from "@/features/agents/TradingComparisonTable";
import { formatSeconds, formatUsd } from "@/features/agents/usage";
import { formatRate } from "@/features/backtesting/backtestFormat";
import { useReviewComparison } from "@/hooks/useAgents";
import { formatCount } from "@/lib/format";
import { toResourceView } from "@/lib/resourceView";
import type { ReviewComparison } from "@/types/agents";

type QualityRow = ReviewComparison["quality"][number] & { name: string };

const QUALITY_COLUMNS: readonly DataTableColumn<QualityRow>[] = [
  { id: "name", header: "審查", render: (row) => figureCell(row.name) },
  figureColumn("analysed", "問過 LLM", (row) => formatCount(row.analysed_count)),
  figureColumn("usable", "報告有效", (row) => formatRate(row.usable_rate)),
  figureColumn("first_pass", "一次就過", (row) => formatRate(row.first_pass_rate)),
  figureColumn("abstain", "沒有結論", (row) => formatRate(row.abstain_rate)),
  figureColumn("tool_failure", "工具失敗", (row) => formatRate(row.tool_failure_rate)),
  figureColumn("duration", "每個 Setup 耗時", (row) => formatSeconds(row.mean_duration_ms)),
  figureColumn("cost", "估計費用", (row) => formatUsd(row.estimated_cost_usd)),
];

function TradingSection({ comparison }: { comparison: ReviewComparison }) {
  const names = comparison.conditions.map(({ name }) => name);
  const { after_cutoff: afterCutoff, all } = comparison.trading;

  if (all === null && afterCutoff === null) {
    return (
      <p className="px-card text-muted">
        這幾份審查沒有「都判斷過、而且有成交結果」的 Setup，所以沒有交易面的比較。
      </p>
    );
  }
  return (
    <>
      {afterCutoff !== null && (
        <TradingComparisonTable
          comparison={afterCutoff}
          label="知識截止日之後的比較"
          names={names}
        />
      )}
      {afterCutoff === null && (
        <p className="px-card text-warning">
          沒有模型知識截止日之後的 Setup：下面的行情模型可能在訓練時看過，不能當作證據。
        </p>
      )}
      {all !== null && (
        <details>
          <summary className="cursor-pointer px-card pb-2 text-small text-secondary hover:text-ink">
            全部的 Setup（包含模型可能看過的行情）
          </summary>
          <TradingComparisonTable comparison={all} label="全部 Setup 的比較" names={names} />
        </details>
      )}
    </>
  );
}

function ComparisonBody({ comparison }: { comparison: ReviewComparison }) {
  const nameOf = new Map(comparison.conditions.map(({ id, name }) => [id, name]));
  const rows = comparison.quality.map((quality) => ({
    ...quality,
    name: nameOf.get(quality.review_set_id) ?? quality.review_set_id,
  }));
  const differing = comparison.differing_conditions.map(describeCondition);

  return (
    <div className="flex flex-col gap-6 pb-card">
      <p className="px-card text-secondary">
        {differing.length === 0
          ? "這幾份審查的條件完全相同。"
          : `不同的條件：${differing.join("、")}。`}
        {differing.length > 1 && "不同的條件不只一項，差別不能歸因到其中任何一項。"}
      </p>
      <div>
        <h3 className="px-card pb-2 text-small font-medium text-ink">回答的品質與成本</h3>
        <DataTable
          columns={QUALITY_COLUMNS}
          emptyMessage="沒有品質的資料。"
          getRowKey={(row) => row.review_set_id}
          label="回答的品質與成本"
          minWidthClass="min-w-240"
          rows={rows}
          skeletonRowCount={2}
        />
      </div>
      <h3 className="px-card text-small font-medium text-ink">對交易結果的影響</h3>
      <TradingSection comparison={comparison} />
      <DetailSection className="px-card" title="說明">
        <NoteList label="比較的說明" notes={comparison.notes} />
      </DetailSection>
    </div>
  );
}

/** 勾選的幾份審查的比較。只讀取已經存下來的紀錄，不會呼叫 LLM。 */
export function ReviewComparisonCard({ ids }: { ids: readonly string[] }) {
  const query = useReviewComparison(ids);

  return (
    <ResourceCard
      errorTitle="無法比較這幾份審查"
      onRetry={() => void query.refetch()}
      title="審查的比較"
      view={toResourceView(query, "discard")}
    >
      {(comparison) =>
        comparison === null ? (
          <p className="px-card pb-card text-muted" role="status">
            正在比較…
          </p>
        ) : (
          <ComparisonBody comparison={comparison} />
        )
      }
    </ResourceCard>
  );
}
