import { Card } from "@/components/Card";
import { ErrorState } from "@/components/ErrorState";
import { Skeleton } from "@/components/Skeleton";
import { StatusBadge } from "@/components/StatusBadge";
import { EMPTY_VALUE, formatLatencyMs } from "@/lib/format";
import type { ResourceView } from "@/lib/resourceView";
import {
  COMPONENT_STATUS_PRESENTATION,
  resolveSystemStatus,
  SYSTEM_STATUS_PRESENTATION,
} from "@/lib/status";
import type { ComponentHealth, HealthReport } from "@/types/system";

/** 載入中顯示的列數，與目前後端回報的元件數相同，資料到了版面不會跳動。 */
const SKELETON_ROW_COUNT = 4;

const HEADER_CELL = "h-9 pr-4 font-normal";
const BODY_CELL = "h-row pr-4";

function LatencyValue({ latencyMs }: { latencyMs: number | null }) {
  if (latencyMs === null) {
    return <span className="text-muted">{EMPTY_VALUE}</span>;
  }
  return (
    <>
      <span className="figure text-ink">{formatLatencyMs(latencyMs)}</span>
      <span className="text-small text-muted"> ms</span>
    </>
  );
}

type ComponentRowProps = {
  name: string;
  component: ComponentHealth;
};

function ComponentRow({ name, component }: ComponentRowProps) {
  return (
    <tr className="border-t border-rule">
      <th className={`${BODY_CELL} py-2 pl-card text-left font-normal`} scope="row">
        <span className="figure text-ink">{name}</span>
        {/* 手機寬度放不下說明欄，改成元件名稱下方的第二行。 */}
        <span className="block text-small text-muted sm:hidden">{component.detail}</span>
      </th>
      <td className={BODY_CELL}>
        <StatusBadge {...COMPONENT_STATUS_PRESENTATION[component.status]} />
      </td>
      <td className={`${BODY_CELL} hidden text-secondary sm:table-cell`}>{component.detail}</td>
      <td className="h-row pr-card text-right whitespace-nowrap">
        <LatencyValue latencyMs={component.latency_ms} />
      </td>
    </tr>
  );
}

function SkeletonRow() {
  return (
    <tr aria-hidden="true" className="border-t border-rule">
      <td className={`${BODY_CELL} pl-card`}>
        <Skeleton className="h-3 w-20" />
      </td>
      <td className={BODY_CELL}>
        <Skeleton className="h-5 w-14" />
      </td>
      <td className={`${BODY_CELL} hidden sm:table-cell`}>
        <Skeleton className="h-3 w-40" />
      </td>
      <td className="h-row pr-card">
        <Skeleton className="ml-auto h-3 w-12" />
      </td>
    </tr>
  );
}

type ComponentTableProps = {
  /** 還在載入時為 null。key 由後端決定，之後增加的元件會自動出現。 */
  components: HealthReport["components"] | null;
};

function ComponentTable({ components }: ComponentTableProps) {
  const entries = components === null ? null : Object.entries(components);

  if (entries !== null && entries.length === 0) {
    return <p className="px-card pb-card text-muted">後端沒有回報任何元件。</p>;
  }
  return (
    <table className="w-full border-collapse">
      <thead>
        <tr className="text-left text-small text-muted">
          <th className={`${HEADER_CELL} w-1/2 pl-card sm:w-1/4`} scope="col">
            元件
          </th>
          <th className={`${HEADER_CELL} sm:w-1/5`} scope="col">
            狀態
          </th>
          <th className={`${HEADER_CELL} hidden sm:table-cell`} scope="col">
            說明
          </th>
          <th className="h-9 w-24 pr-card text-right font-normal" scope="col">
            延遲
          </th>
        </tr>
      </thead>
      <tbody>
        {entries === null
          ? Array.from({ length: SKELETON_ROW_COUNT }, (_, index) => <SkeletonRow key={index} />)
          : entries.map(([name, component]) => (
              <ComponentRow component={component} key={name} name={name} />
            ))}
      </tbody>
    </table>
  );
}

type HealthPanelProps = {
  view: ResourceView<HealthReport>;
  onRetry: () => void;
  className?: string;
};

/** System Health：整體狀態，加上每個元件的狀態、說明與延遲。 */
export function HealthPanel({ view, onRetry, className }: HealthPanelProps) {
  const overall = SYSTEM_STATUS_PRESENTATION[resolveSystemStatus(view)];

  return (
    <Card
      aside={<StatusBadge {...overall} />}
      className={className}
      isBusy={view.kind === "loading"}
      title="系統狀態 System Health"
    >
      {view.kind === "error" ? (
        <ErrorState
          error={view.error}
          lastSuccessAt={view.lastSuccessAt}
          onRetry={onRetry}
          title="無法取得系統狀態"
        />
      ) : (
        <div className="pb-2">
          <ComponentTable components={view.kind === "ready" ? view.data.components : null} />
        </div>
      )}
    </Card>
  );
}
