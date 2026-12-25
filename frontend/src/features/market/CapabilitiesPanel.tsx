import { ResourceCard } from "@/components/ResourceCard";
import { Skeleton } from "@/components/Skeleton";
import { StatusBadge } from "@/components/StatusBadge";
import { formatCount } from "@/lib/format";
import type { ResourceView } from "@/lib/resourceView";
import type { StatusPresentation } from "@/lib/status";
import type { Capability } from "@/types/market";

import { CAPABILITY_LABELS, labelFor } from "./labels";

const SKELETON_CELL_COUNT = 3;

/** 格線只畫在格子之間（與總覽頁的模組路線圖相同的做法）。 */
const GRID_CLASSES = "-mt-px -ml-px grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-3";
const CELL_CLASSES = "flex flex-col gap-1.5 border-t border-l border-rule px-card py-4";

/** 不支援不是故障，而是這個資料來源的限制：用琥珀色提醒，不用紅色。 */
const SUPPORT_PRESENTATION: Record<"supported" | "unsupported", StatusPresentation> = {
  supported: { label: "支援", tone: "neutral" },
  unsupported: { label: "不支援", tone: "warning" },
};

/** 支援的資料類型數量，由清單本身算出來。 */
export function countSupported(capabilities: readonly Capability[]): number {
  return capabilities.filter((capability) => capability.supported).length;
}

function CapabilityCell({ capability }: { capability: Capability }) {
  const { supported, note } = capability;
  const presentation = SUPPORT_PRESENTATION[supported ? "supported" : "unsupported"];

  return (
    <li className={CELL_CLASSES}>
      <div className="flex items-center justify-between gap-3">
        <span className={`font-medium ${supported ? "text-ink" : "text-secondary"}`}>
          {labelFor(CAPABILITY_LABELS, capability.capability)}
        </span>
        <StatusBadge {...presentation} />
      </div>
      <span className="figure text-small text-muted">{capability.capability}</span>
      {note !== "" && (
        <p className="text-small text-secondary">
          {/* 不支援的項目，後端的 note 就是原因。 */}
          {supported ? note : `原因：${note}`}
        </p>
      )}
    </li>
  );
}

function CapabilityGridSkeleton() {
  return (
    <ul aria-hidden="true" className={GRID_CLASSES}>
      {Array.from({ length: SKELETON_CELL_COUNT }, (_, index) => (
        <li className={CELL_CLASSES} key={index}>
          <Skeleton className="h-5 w-24" />
          <Skeleton className="h-3 w-40" />
        </li>
      ))}
    </ul>
  );
}

function CapabilityGrid({ capabilities }: { capabilities: readonly Capability[] }) {
  if (capabilities.length === 0) {
    return <p className="px-card pb-card text-muted">後端沒有回報任何資料類型。</p>;
  }
  return (
    <ul className={GRID_CLASSES}>
      {capabilities.map((capability) => (
        <CapabilityCell capability={capability} key={capability.capability} />
      ))}
    </ul>
  );
}

type CapabilitiesPanelProps = {
  view: ResourceView<readonly Capability[]>;
  onRetry: () => void;
  className?: string;
};

/** 資料來源能力：交易所 adapter 支援哪些資料類型、有什麼限制，以及哪些不支援與原因。 */
export function CapabilitiesPanel({ view, onRetry, className }: CapabilitiesPanelProps) {
  return (
    <ResourceCard
      aside={(capabilities) =>
        capabilities.length > 0 && (
          <p className="text-small whitespace-nowrap text-muted">
            <span className="figure text-ink">{formatCount(countSupported(capabilities))}</span> /{" "}
            <span className="figure">{formatCount(capabilities.length)}</span> 支援
          </p>
        )
      }
      className={className}
      errorTitle="無法取得資料來源能力"
      onRetry={onRetry}
      title="資料來源能力 Capabilities"
      view={view}
    >
      {(capabilities) => (
        <div className="overflow-hidden rounded-b-card">
          {capabilities === null ? (
            <CapabilityGridSkeleton />
          ) : (
            <CapabilityGrid capabilities={capabilities} />
          )}
        </div>
      )}
    </ResourceCard>
  );
}
