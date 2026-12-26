import { DETAIL_GRID, DetailItem } from "@/components/DetailList";

import type { PerformanceFact } from "./performanceFacts";

type PerformanceFactItemProps = {
  fact: PerformanceFact;
  /** 對照用的數字（未扣成本）用較淡的顏色，不跟績效混在一起。 */
  isMuted?: boolean;
};

/** 清單裡的一項：值，以及值下面的說明（信賴區間、算不出來的原因）。放在 `<dl>` 裡面。 */
export function PerformanceFactItem({ fact, isMuted = false }: PerformanceFactItemProps) {
  return (
    <DetailItem label={fact.label}>
      <span className={`figure break-words ${isMuted ? "text-muted" : "text-ink"}`}>
        {fact.value}
      </span>
      {fact.note !== null && (
        <span className="block text-small break-words text-muted">{fact.note}</span>
      )}
    </DetailItem>
  );
}

type PerformanceFactListProps = {
  /** 清單的名稱，給輔助科技用。 */
  label: string;
  facts: readonly PerformanceFact[];
  isMuted?: boolean;
};

/** 「名稱：值」的清單；值是已經格式化好的文字，原樣顯示。 */
export function PerformanceFactList({ label, facts, isMuted = false }: PerformanceFactListProps) {
  return (
    <dl aria-label={label} className={DETAIL_GRID}>
      {facts.map((fact) => (
        <PerformanceFactItem fact={fact} isMuted={isMuted} key={fact.label} />
      ))}
    </dl>
  );
}
