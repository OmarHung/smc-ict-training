import { FactList, type Fact } from "@/components/FactList";
import { ResourceCard } from "@/components/ResourceCard";
import { StatusBadge } from "@/components/StatusBadge";
import { formatPointRange, formatPoints } from "@/features/research/researchLabels";
import { usePatternHealth } from "@/hooks/useMonitoring";
import { formatCount, formatUtcMinute } from "@/lib/format";
import { toResourceView } from "@/lib/resourceView";
import type { PatternHealth } from "@/types/monitoring";

import { HEALTH_PRESENTATION } from "./monitoringLabels";

function listFacts(item: PatternHealth): Fact[] {
  return [
    { label: "最近兩年比隨機好（百分點）", value: formatPoints(item.difference) },
    { label: "95% 區間", value: formatPointRange(item) },
    { label: "當初（2020-03～2025-01）", value: formatPoints(item.baseline_difference) },
    { label: "最近兩年出現次數", value: formatCount(item.event_count) },
  ];
}

function PatternHealthList({ items }: { items: PatternHealth[] | null }) {
  if (items === null) {
    return <p className="px-card pb-card text-muted">正在讀取…</p>;
  }
  const latest = items[0];
  if (latest === undefined) {
    return <p className="px-card pb-card text-muted">還沒有結果。每週一行情到齊之後會自動計算。</p>;
  }
  return (
    <>
      <p className="px-card pb-4 text-secondary">
        算到 {formatUtcMinute(latest.as_of)}，每週一更新。「看不出來」代表區間包含
        0：不能說還有效，也不能說已經失效。
      </p>
      <ul aria-label="型態準度">
        {items.map((item) => (
          <li
            className="flex flex-col gap-4 border-t border-rule px-card py-4"
            key={`${item.timeframe}:${item.pattern}`}
          >
            <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1">
              <h3 className="min-w-0 font-medium text-ink">
                {item.timeframe} {item.label}
              </h3>
              <StatusBadge {...HEALTH_PRESENTATION[item.status]} />
            </div>
            <FactList facts={listFacts(item)} />
          </li>
        ))}
      </ul>
      <p className="border-t border-rule px-card py-4 text-small text-muted">
        只看得出明顯的變差：型態出現的次數有限，小幅的變化要好幾年才分得出來。這裡不含交易成本。
      </p>
    </>
  );
}

/** 型態現在還準不準：最近兩年和當初通過檢驗時相比。 */
export function PatternHealthCard() {
  const query = usePatternHealth();
  return (
    <ResourceCard
      errorTitle="無法取得型態準度"
      onRetry={() => void query.refetch()}
      title="型態準度"
      view={toResourceView(query, "keep")}
    >
      {(items) => <PatternHealthList items={items} />}
    </ResourceCard>
  );
}
