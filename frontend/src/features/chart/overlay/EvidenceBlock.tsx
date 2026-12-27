import { StatusBadge } from "@/components/StatusBadge";
import { formatPointRange, formatPoints } from "@/features/research/researchLabels";

import {
  breakEvenRate,
  describeCost,
  describeCount,
  EVIDENCE_PERIOD,
  formatR,
  formatRate,
  formatRRange,
  LEVEL_EXPLANATIONS,
  presentLevel,
  UNTESTED_TEXT,
  type EvidenceRow,
  type ItemEvidence,
} from "./patternEvidence";

function Figure({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-baseline gap-1.5">
      <dt className="text-muted">{label}</dt>
      <dd className="figure text-ink">{value}</dd>
    </div>
  );
}

function EvidenceFigures({ row }: { row: EvidenceRow }) {
  return (
    <dl className="flex flex-wrap items-baseline gap-x-5 gap-y-1">
      <Figure label="成立率" value={formatRate(row.hitRate)} />
      <Figure label="隨機" value={formatRate(row.randomRate)} />
      <Figure label="打平約需" value={formatRate(breakEvenRate(row.timeframe))} />
      <Figure
        label="比隨機（百分點）"
        value={`${formatPoints(row.difference)}（${formatPointRange(row)}）`}
      />
      <Figure label="扣成本平均" value={`${formatR(row.netR)}（${formatRRange(row)}）`} />
      <Figure label="次數" value={describeCount(row)} />
    </dl>
  );
}

/** 標記明細裡的歷史證據：先講結論，再列數字，最後說明它不是這一次的機率。 */
export function EvidenceBlock({ evidence }: { evidence: ItemEvidence }) {
  if (evidence.kind === "untested") {
    return <p className="text-muted">歷史證據：{UNTESTED_TEXT}</p>;
  }
  const { row, notes } = evidence;
  return (
    <section
      aria-label="歷史證據"
      className="my-1 flex flex-col gap-1 border-l-2 border-control pl-3"
    >
      <p className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <StatusBadge {...presentLevel(row)} />
        <span className="text-ink">
          {LEVEL_EXPLANATIONS[row.level]}。扣成本：{describeCost(row)}。
        </span>
      </p>
      <EvidenceFigures row={row} />
      <p className="text-muted">
        BTC、ETH {row.timeframe}，{EVIDENCE_PERIOD}。這是過去的統計，不是這一次會成立的機率。
        {notes.join("")}
      </p>
    </section>
  );
}
