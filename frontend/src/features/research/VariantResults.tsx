import { DetailSection } from "@/components/DetailList";
import { FactList, type Fact } from "@/components/FactList";
import { StatusBadge } from "@/components/StatusBadge";
import { formatRate } from "@/features/backtesting/backtestFormat";
import { formatCount } from "@/lib/format";
import type { VariantResult } from "@/types/research";

import {
  describeFailure,
  formatP,
  formatPointRange,
  formatPoints,
  presentResearchVerdict,
} from "./researchLabels";

function listEffectFacts({ effect, adjusted_p: adjusted }: VariantResult): Fact[] {
  if (effect === null) {
    return [{ label: "出現次數", value: "0" }];
  }
  return [
    { label: "出現次數", value: formatCount(effect.count) },
    { label: "命中率", value: formatRate(effect.hit_rate) },
    { label: "隨機時刻的命中率", value: formatRate(effect.expected_rate) },
    { label: "比隨機好（百分點）", value: formatPoints(effect.difference) },
    { label: "95% 區間", value: formatPointRange(effect) },
    { label: "修正後的 p 值", value: formatP(adjusted) },
  ];
}

function listImprovementFacts(result: VariantResult): Fact[] {
  return [
    { label: "差距（百分點）", value: formatPoints(result.improvement?.difference) },
    { label: "95% 區間", value: formatPointRange(result.improvement) },
    { label: "修正後的 p 值", value: formatP(result.improvement_adjusted_p) },
  ];
}

type VariantResultProps = {
  title: string;
  /** 還沒有結果時是 null。 */
  result: VariantResult | null;
};

/** 一組條件的成績：比隨機好多少、比不符合條件的好多少、每一年的表現。 */
export function VariantResultItem({ title, result }: VariantResultProps) {
  return (
    <li className="flex flex-col gap-4 border-t border-rule px-card py-5">
      <div className="flex flex-wrap items-center gap-3">
        {result !== null && <StatusBadge {...presentResearchVerdict(result.verdict)} />}
        <h3 className="min-w-0 font-medium break-words text-ink">{title}</h3>
      </div>
      {result !== null && (
        <>
          {result.failures.length > 0 && (
            <p className="text-secondary">{result.failures.map(describeFailure).join("；")}。</p>
          )}
          <FactList facts={listEffectFacts(result)} />
          {result.improvement !== null && (
            <DetailSection heading="h4" title="和不符合條件的同一種型態比">
              <FactList facts={listImprovementFacts(result)} />
            </DetailSection>
          )}
          {result.years.length > 0 && (
            <DetailSection heading="h4" title="每一年比隨機好多少（百分點）">
              <ul className="flex flex-wrap gap-x-6 gap-y-2">
                {result.years.map(({ year, count, difference }) => (
                  <li className="figure text-secondary" key={year}>
                    <span className="text-muted">{year}</span> {formatPoints(difference)}{" "}
                    <span className="text-small text-muted">（{count} 次）</span>
                  </li>
                ))}
              </ul>
            </DetailSection>
          )}
        </>
      )}
    </li>
  );
}
