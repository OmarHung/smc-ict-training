"use client";

import { DETAIL_GRID, DetailItem } from "@/components/DetailList";
import { ResourceCard } from "@/components/ResourceCard";
import { TimeRange } from "@/components/TimeRange";
import { useDatasetStatistics } from "@/hooks/useDatasets";
import { toResourceView } from "@/lib/resourceView";
import type { DatasetStatisticsContent } from "@/types/dataset";

import { listOutcomeGroups } from "./datasetStatistics";
import { OutcomeTable } from "./OutcomeTable";
import {
  ClassBalanceSection,
  FeaturesSection,
  ResolutionSection,
  SplitsSection,
  TableSection,
} from "./StatisticsSections";

/** 統計區塊最上方的提醒：這些數字很容易被誤讀成勝率與績效。 */
const NOT_PERFORMANCE_NOTICE =
  "這是標籤的出現頻率，不是策略績效（每個 Setup 獨立計算，沒有部位管理，也不是回測）。";

function StatisticsBody({ statistics }: { statistics: DatasetStatisticsContent }) {
  const { period } = statistics;

  return (
    <>
      <TableSection title="結果分布 Outcomes">
        <dl className={`${DETAIL_GRID} px-card`}>
          <DetailItem label="樣本期間">
            <TimeRange end={period.last_detected_at} start={period.first_detected_at} />
          </DetailItem>
        </dl>
        <OutcomeTable rows={listOutcomeGroups(statistics.samples)} />
      </TableSection>
      <SplitsSection splits={statistics.splits} />
      <ClassBalanceSection balance={statistics.class_balance} />
      <FeaturesSection features={statistics.features} />
      <ResolutionSection labels={statistics.labels} />
    </>
  );
}

type DatasetStatisticsPanelProps = {
  /** 建好的版本；還沒建好的版本沒有統計，不可以掛載這個元件（後端會回 409）。 */
  versionId: string;
};

/**
 * 一個版本的統計（`GET /datasets/{id}/statistics`）：結果分布與各種分組、切分、類別平衡、
 * 特徵缺值與標籤的判定方式。最上方固定說明這些數字是標籤的出現頻率，不是策略績效。
 */
export function DatasetStatisticsPanel({ versionId }: DatasetStatisticsPanelProps) {
  const query = useDatasetStatistics(versionId);
  const view = toResourceView(query, "keep");

  return (
    <ResourceCard
      errorTitle="無法取得這個版本的統計"
      onRetry={() => void query.refetch()}
      title="統計 Statistics"
      view={view}
    >
      {(data) => (
        <div className="flex flex-col gap-5 pb-card">
          <p
            className="mx-card rounded-chip border-l-2 border-warning bg-warning-bg px-3 py-2 font-medium text-warning"
            role="note"
          >
            {NOT_PERFORMANCE_NOTICE}
          </p>
          {data === null ? (
            <p className="px-card text-muted" role="status">
              正在讀取這個版本的統計…
            </p>
          ) : (
            <StatisticsBody statistics={data.statistics} />
          )}
        </div>
      )}
    </ResourceCard>
  );
}
