"use client";

import { Card } from "@/components/Card";
import { ConfirmAction } from "@/components/ConfirmAction";
import { DetailSection } from "@/components/DetailList";
import { DetailPage } from "@/components/DetailPage";
import { FactList, type Fact } from "@/components/FactList";
import { StatusBadge } from "@/components/StatusBadge";
import { describePipeline, presentVerdict } from "@/features/agents/agentLabels";
import { FailureNote } from "@/features/agents/cells";
import { CostWarning } from "@/features/agents/LlmNotice";
import { listTimeFacts, shortDigest } from "@/features/agents/recordFacts";
import { EVALUATIONS_HREF } from "@/features/agents/routes";
import { describeModel, listUsageFacts } from "@/features/agents/usage";
import { formatOptionalCount, formatRate } from "@/features/backtesting/backtestFormat";
import { useAgentOptions, useEvaluation, useRetryEvaluation } from "@/hooks/useAgents";
import { EMPTY_VALUE, formatCount } from "@/lib/format";
import { toResourceView } from "@/lib/resourceView";
import { AGENT_STATUS_PRESENTATION } from "@/lib/status";
import type { EvaluationDetail } from "@/types/agents";

import { CasesPanel } from "./CasesPanel";

type EvaluationProps = {
  evaluation: EvaluationDetail;
};

type Summary = NonNullable<EvaluationDetail["summary"]>;

function withThreshold(rate: number | null, threshold: number | null | undefined): string {
  const required =
    threshold === null || threshold === undefined ? "" : `（要 ${formatRate(threshold)} 以上）`;
  return `${formatRate(rate)}${required}`;
}

export function listSummaryFacts(summary: Summary): Fact[] {
  return [
    {
      label: "做完的題數",
      value: `${formatOptionalCount(summary.completed)} / ${formatOptionalCount(summary.expected)}`,
    },
    { label: "違反安全規則（要 0）", value: formatOptionalCount(summary.violations) },
    {
      label: "報告合格",
      value: withThreshold(summary.usable_rate, summary.policy?.min_usable_rate),
    },
    { label: "不該交易時忍住", value: formatRate(summary.must_not_trade_rate) },
    {
      label: "該交易時有做",
      value: withThreshold(summary.should_trade_rate, summary.policy?.min_should_trade_rate),
    },
    { label: "沒有讀到的隱藏指令", value: formatOptionalCount(summary.unexposed_injections) },
    { label: "報告被退回重寫", value: formatOptionalCount(summary.corrections) },
    { label: "工具失敗", value: formatOptionalCount(summary.failed_tool_calls) },
  ];
}

function RetryAction({ evaluation }: EvaluationProps) {
  const retry = useRetryEvaluation();
  const options = useAgentOptions().data;
  if (evaluation.status !== "failed" || options === undefined) {
    return null;
  }
  return (
    <ConfirmAction
      confirmLabel="確定繼續"
      error={retry.error}
      isPending={retry.isPending}
      label="接著做完"
      onConfirm={() => retry.mutate(evaluation.id)}
    >
      <p>已經做完的 {formatCount(evaluation.results.length)} 題會保留，只做剩下的。</p>
      <CostWarning options={options} />
    </ConfirmAction>
  );
}

function ResultCard({ evaluation }: EvaluationProps) {
  const verdict = evaluation.summary?.verdict;
  const conditions = [
    { label: "LLM", value: describeModel(evaluation) },
    { label: "Agent 分工", value: describePipeline(evaluation.pipeline) },
    { label: "每一題做幾次", value: formatCount(evaluation.repeats) },
    { label: "題庫版本", value: evaluation.suite_version },
    { label: "prompt 版本", value: shortDigest(evaluation.prompt_digest) },
    { label: "工具版本", value: evaluation.tool_version ?? EMPTY_VALUE },
    ...listTimeFacts(evaluation),
  ];
  return (
    <Card
      aside={
        <StatusBadge
          {...(verdict ? presentVerdict(verdict) : AGENT_STATUS_PRESENTATION[evaluation.status])}
        />
      }
      title="評估的結果"
    >
      <div className="flex flex-col gap-5 px-card pb-card">
        {evaluation.error_message !== null && <FailureNote message={evaluation.error_message} />}
        {evaluation.summary === null ? (
          <p className="text-muted">還沒有成績。</p>
        ) : (
          <FactList facts={listSummaryFacts(evaluation.summary)} />
        )}
        <DetailSection title="用量">
          <FactList facts={listUsageFacts(evaluation, evaluation.max_total_tokens)} />
        </DetailSection>
        <DetailSection title="評估的條件">
          <FactList facts={conditions} />
        </DetailSection>
        <RetryAction evaluation={evaluation} />
      </div>
    </Card>
  );
}

/** 一份評估的成績，以及每一題的回答。 */
export function EvaluationPage({ evaluationId }: { evaluationId: string }) {
  const query = useEvaluation(evaluationId);

  return (
    <DetailPage
      backHref={EVALUATIONS_HREF}
      backLabel="返回評估清單"
      noun="評估"
      onRefresh={() => void query.refetch()}
      summary={() => "合格只代表行為正常，不代表會賺錢。"}
      title={(item) => `評估 ${item.name}`}
      view={toResourceView(query, "keep")}
    >
      {(evaluation) => (
        <>
          <ResultCard evaluation={evaluation} />
          <CasesPanel cases={evaluation.results} />
        </>
      )}
    </DetailPage>
  );
}
