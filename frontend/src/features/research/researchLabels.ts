import { EMPTY_VALUE } from "@/lib/format";
import { SYNC_JOB_STATUS_PRESENTATION, type StatusPresentation } from "@/lib/status";
import type { Condition, Experiment, Proposal, ResearchCatalog } from "@/types/research";

export const RESEARCH_HREF = "/research";
export const experimentHref = (id: string) => `${RESEARCH_HREF}/${encodeURIComponent(id)}`;

const CHOICE_LABELS: Readonly<Record<string, string>> = {
  aligned: "順著大週期",
  against: "逆著大週期",
  none: "大週期沒有方向",
  asia: "亞洲（UTC 0～7 點）",
  london: "倫敦（UTC 7～13 點）",
  new_york: "紐約（UTC 13～21 點）",
  late: "深夜（UTC 21～24 點）",
  bullish: "看漲",
  bearish: "看跌",
};
const OPERATOR_SIGNS = { gte: "≥", lte: "≤", eq: "：" } as const;

/** 通過只代表值得拿去驗收；綠色留給在沒看過的資料上也成立的。 */
const VERDICTS: Readonly<Record<string, StatusPresentation>> = {
  candidate: { label: "通過，待驗收", tone: "warning" },
  rejected: { label: "沒有通過", tone: "neutral" },
  insufficient: { label: "樣本不足", tone: "muted" },
  supported: { label: "成立", tone: "positive" },
  inconclusive: { label: "還不能確定", tone: "warning" },
  refuted: { label: "不成立", tone: "negative" },
};
const FAILURES: Readonly<Record<string, string>> = {
  edge: "沒有明顯比隨機時刻好",
  improvement: "沒有明顯比不符合條件的同一種型態好",
  years: "不是大多數年份都有效",
};

export const describeChoice = (value: string) => CHOICE_LABELS[value] ?? value;
export const describeFailure = (code: string) => FAILURES[code] ?? code;

export function presentResearchVerdict(verdict: string): StatusPresentation {
  return VERDICTS[verdict] ?? { label: verdict, tone: "muted" };
}

export function describePattern(key: string, catalog: ResearchCatalog | undefined): string {
  return catalog?.patterns.find((pattern) => pattern.key === key)?.label ?? key;
}

function describeValue({ value }: Condition): string {
  if (typeof value === "boolean") {
    return value ? "是" : "否";
  }
  return typeof value === "string" ? describeChoice(value) : ` ${value}`;
}

export function describeCondition(
  condition: Condition,
  catalog: ResearchCatalog | undefined,
): string {
  const label = catalog?.features.find((feature) => feature.key === condition.feature)?.label;
  return `${label ?? condition.feature}${condition.op === "eq" ? "" : " "}${OPERATOR_SIGNS[condition.op]}${describeValue(condition)}`;
}

/** 一組條件；空的代表型態本身。 */
export function describeVariant(
  conditions: readonly Condition[],
  catalog: ResearchCatalog | undefined,
): string {
  return conditions.length === 0
    ? "不加條件（型態本身）"
    : conditions.map((condition) => describeCondition(condition, catalog)).join("，而且 ");
}

/** 命中率的差，以百分點表示。 */
export function formatPoints(value: number | null | undefined): string {
  if (value === null || value === undefined) {
    return EMPTY_VALUE;
  }
  const points = (value * 100).toFixed(1);
  return value > 0 ? `+${points}` : points;
}

export function formatPointRange(
  range: { low: number | null; high: number | null } | null,
): string {
  return range === null || range.low === null || range.high === null
    ? EMPTY_VALUE
    : `${formatPoints(range.low)}～${formatPoints(range.high)}`;
}

const SMALLEST_P = 0.001;

export function formatP(value: number | null): string {
  if (value === null) {
    return EMPTY_VALUE;
  }
  return value < SMALLEST_P ? "< 0.001" : value.toFixed(3);
}

/** 完成之後顯示有沒有通過的條件，還沒完成時顯示工作的狀態。 */
export function presentExperiment(experiment: Experiment): StatusPresentation {
  if (experiment.status !== "succeeded") {
    return SYNC_JOB_STATUS_PRESENTATION[experiment.status];
  }
  return experiment.candidate_count
    ? { label: `${experiment.candidate_count} 組通過，待驗收`, tone: "warning" }
    : { label: "沒有條件通過", tone: "neutral" };
}

const PROPOSAL_REVIEWS: Readonly<
  Record<NonNullable<Proposal["review_status"]>, StatusPresentation>
> = {
  draft: { label: "等待審核", tone: "warning" },
  blocked: { label: "檢查沒有通過", tone: "muted" },
  registered: { label: "已登記，等新行情", tone: "neutral" },
  rejected: { label: "已退回", tone: "muted" },
};

/** 完成之後顯示審核的狀態，還沒完成時顯示工作的狀態。 */
export function presentProposal(proposal: Proposal): StatusPresentation {
  return proposal.review_status === null
    ? SYNC_JOB_STATUS_PRESENTATION[proposal.status]
    : PROPOSAL_REVIEWS[proposal.review_status];
}
