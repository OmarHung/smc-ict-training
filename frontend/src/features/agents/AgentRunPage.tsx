"use client";

import { Card } from "@/components/Card";
import { DetailPage } from "@/components/DetailPage";
import { FactList, type Fact } from "@/components/FactList";
import { StatusBadge } from "@/components/StatusBadge";
import {
  describeSession,
  describeTrend,
  describeVolatility,
} from "@/features/backtesting/backtestLabels";
import { useAgentRun, useReviewSet } from "@/hooks/useAgents";
import { EMPTY_VALUE, formatCount, formatUtcDateTime, formatUtcMinute } from "@/lib/format";
import { toResourceView } from "@/lib/resourceView";
import { describeDirection } from "@/lib/setupLabels";
import type { AgentRunDetail, ReviewSetDetail } from "@/types/agents";

import { describeReason, presentOutcome } from "./agentLabels";
import { observationHref, reviewHref, REVIEWS_HREF } from "./routes";
import { StepsPanel } from "./StepsPanel";
import { ToolCallsPanel } from "./ToolCallsPanel";
import { describeModel } from "./usage";

function listRunFacts(run: AgentRunDetail): Fact[] {
  const context = run.run_context;
  const optional = (value: string | null | undefined, describe: (code: string) => string) =>
    value === null || value === undefined ? EMPTY_VALUE : describe(value);
  return [
    { label: "標的", value: run.symbol },
    { label: "Setup 定義", value: context.candidate_definition ?? EMPTY_VALUE },
    { label: "方向", value: optional(context.candidate_direction, describeDirection) },
    { label: "Setup 成立", value: formatUtcMinute(run.as_of) },
    { label: "趨勢", value: optional(context.regime?.trend, describeTrend) },
    { label: "波動", value: optional(context.regime?.volatility, describeVolatility) },
    { label: "時段", value: context.sessions.map(describeSession).join("、") || EMPTY_VALUE },
    { label: "判斷存下來的時間", value: formatUtcDateTime(run.created_at) },
    { label: "token", value: formatCount(run.total_tokens) },
    { label: "Setup 編號", value: run.setup_id },
  ];
}

function ConclusionCard({ run, owner }: { run: AgentRunDetail; owner?: ReviewSetDetail }) {
  return (
    <Card aside={<StatusBadge {...presentOutcome(run.outcome)} />} title="結論">
      <div className="flex flex-col gap-5 px-card pb-card">
        <p className="text-ink">{describeReason(run.reason)}</p>
        {run.detail !== "" && (
          <p className="break-words whitespace-pre-wrap text-secondary">{run.detail}</p>
        )}
        {owner !== undefined && (
          <p className="text-small text-muted">由 {describeModel(owner)} 判斷</p>
        )}
        <FactList facts={listRunFacts(run)} />
      </div>
    </Card>
  );
}

/** 返回這個 Setup 所屬的審查或旁觀；還不知道屬於哪一種時回到審查清單。 */
function resolveBack(owner: ReviewSetDetail | undefined): { href: string; label: string } {
  if (owner === undefined) {
    return { href: REVIEWS_HREF, label: "返回審查清單" };
  }
  return owner.account_id === null
    ? { href: reviewHref(owner.id), label: `返回審查 ${owner.name}` }
    : { href: observationHref(owner.id), label: `返回旁觀 ${owner.name}` };
}

/** 一個 Setup 的完整紀錄：結論、每個角色的報告，以及它們看過的所有資料。 */
export function AgentRunPage({ runId }: { runId: string }) {
  const query = useAgentRun(runId);
  const owner = useReviewSet(query.data?.review_set_id ?? null).data;
  const back = resolveBack(owner);

  return (
    <DetailPage
      backHref={back.href}
      backLabel={back.label}
      noun="判斷紀錄"
      onRefresh={() => void query.refetch()}
      summary={(run) => `${presentOutcome(run.outcome).label}：${describeReason(run.reason)}`}
      title={(run) => `${run.symbol} · ${formatUtcMinute(run.as_of)}`}
      view={toResourceView(query, "keep")}
    >
      {(run) => (
        <>
          <ConclusionCard owner={owner} run={run} />
          <StepsPanel steps={run.steps} />
          <ToolCallsPanel calls={run.tool_calls} />
        </>
      )}
    </DetailPage>
  );
}
