import { FactList, type Fact } from "@/components/FactList";
import { ResourceCard } from "@/components/ResourceCard";
import { StatusBadge } from "@/components/StatusBadge";
import { useModelDrift } from "@/hooks/useMonitoring";
import { formatCount, formatUtcMinute } from "@/lib/format";
import { toResourceView } from "@/lib/resourceView";
import type { DriftPart, ModelDrift, ModelDriftReport } from "@/types/monitoring";

import { DRIFT_PRESENTATION } from "./monitoringLabels";

const NO_VALUE = "—";

function listFacts({
  sample_count: count,
  min_samples: needed,
  outside_count: outside,
  performance,
}: ModelDrift): Fact[] {
  return [
    { label: `最近的候選（滿 ${needed} 筆才判斷）`, value: formatCount(count) },
    { label: "超出訓練期範圍", value: `${formatCount(outside)} 筆` },
    {
      label: "模型放行的模擬成交",
      value:
        performance === null
          ? NO_VALUE
          : `${formatCount(performance.trades)} 筆，累計 ${performance.total_r.toFixed(2)}R`,
    },
  ];
}

function PartRow({ label, part }: { label: string; part: DriftPart }) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1">
      <span className="min-w-0 text-secondary">
        {label}
        {part.score !== null && part.limit !== null && (
          <span className="block text-small text-muted">
            差異 {part.score.toFixed(2)}，門檻 {part.limit.toFixed(2)}
          </span>
        )}
        {part.changed.length > 0 && (
          <span className="block break-words text-small text-muted">{part.changed.join("、")}</span>
        )}
      </span>
      <StatusBadge {...DRIFT_PRESENTATION[part.status]} />
    </div>
  );
}

function ModelItem({ model }: { model: ModelDrift }) {
  return (
    <li className="flex flex-col gap-4 border-t border-rule px-card py-4">
      <h3 className="font-medium text-ink">{model.name}</h3>
      {model.problems.map((problem) => (
        <p className="break-words text-warning" key={problem}>
          {problem}
        </p>
      ))}
      <PartRow label="輸入" part={model.inputs} />
      <PartRow label="分數" part={model.outputs} />
      <FactList facts={listFacts(model)} />
    </li>
  );
}

function DriftReport({
  report,
  isLoading,
}: {
  report: ModelDriftReport | null;
  isLoading: boolean;
}) {
  if (isLoading) {
    return <p className="px-card pb-card text-muted">正在讀取…</p>;
  }
  if (report === null) {
    return <p className="px-card pb-card text-muted">還沒有算過模型漂移。每週一會自動計算。</p>;
  }
  return (
    <>
      <p className="px-card pb-4 text-secondary">
        算到 {formatUtcMinute(report.as_of)}，每週一更新。和訓練期相比，最近的資料有沒有明顯不同。
      </p>
      <ul aria-label="模型漂移">
        {report.models.map((model) => (
          <ModelItem key={model.key} model={model} />
        ))}
      </ul>
      <p className="border-t border-rule px-card py-4 text-small text-muted">
        輸入改變不代表模型失效，沒有改變也不代表有效。這裡只提醒，不會停用或更換模型。
      </p>
    </>
  );
}

/** 固定的模型最近的輸入與分數，和訓練期相比有沒有改變。 */
export function ModelDriftCard() {
  const query = useModelDrift();
  return (
    <ResourceCard
      errorTitle="無法取得模型漂移"
      onRetry={() => void query.refetch()}
      title="模型漂移"
      view={toResourceView(query, "keep")}
    >
      {(report) => <DriftReport isLoading={query.isPending} report={report} />}
    </ResourceCard>
  );
}
