import { StatusBadge } from "@/components/StatusBadge";
import { EMPTY_VALUE, formatCount } from "@/lib/format";

import { presentOutcome } from "./agentLabels";
import { countOutcomes } from "./recordFacts";

type OutcomeCountsProps = {
  counts: Readonly<Record<string, number>> | null;
};

/** 每種結論各有幾個 Setup；還沒有任何結論時是破折號。 */
export function OutcomeCounts({ counts }: OutcomeCountsProps) {
  const entries = countOutcomes(counts);
  if (entries.length === 0) {
    return <span className="text-muted">{EMPTY_VALUE}</span>;
  }
  return (
    <span className="flex flex-wrap gap-2">
      {entries.map(([code, count]) => {
        const { label, tone } = presentOutcome(code);
        return <StatusBadge key={code} label={`${label} ${formatCount(count)}`} tone={tone} />;
      })}
    </span>
  );
}
