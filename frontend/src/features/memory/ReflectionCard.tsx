"use client";

import { ConfirmAction } from "@/components/ConfirmAction";
import { DetailSection } from "@/components/DetailList";
import { FactList } from "@/components/FactList";
import { ResourceCard } from "@/components/ResourceCard";
import { StatusBadge } from "@/components/StatusBadge";
import { AgentReportView } from "@/features/agents/AgentReportView";
import { FailureNote } from "@/features/agents/cells";
import { CostWarning } from "@/features/agents/LlmNotice";
import { TranscriptView } from "@/features/agents/TranscriptView";
import { describeModel, listUsageFacts } from "@/features/agents/usage";
import { useAgentOptions } from "@/hooks/useAgents";
import { useReflection, useRetryReflection } from "@/hooks/useMemory";
import { formatUtcMinute } from "@/lib/format";
import { toResourceView } from "@/lib/resourceView";
import { AGENT_STATUS_PRESENTATION, REFLECTION_REVIEW_PRESENTATION } from "@/lib/status";
import type { MemoryReflection, MemoryReflectionDetail } from "@/types/memory";

import { ReflectionReviewActions } from "./ReflectionReviewActions";

/** 完成之後顯示審核的狀態，還沒完成時顯示工作的狀態。 */
export function presentReflection(reflection: Pick<MemoryReflection, "status" | "review_status">) {
  return reflection.review_status === null
    ? AGENT_STATUS_PRESENTATION[reflection.status]
    : REFLECTION_REVIEW_PRESENTATION[reflection.review_status];
}

function RetryAction({ reflection }: { reflection: MemoryReflectionDetail }) {
  const retry = useRetryReflection();
  const options = useAgentOptions().data;
  if (reflection.status !== "failed" || options === undefined) {
    return null;
  }
  return (
    <ConfirmAction
      confirmLabel="確定重試"
      error={retry.error}
      isPending={retry.isPending}
      label="重試這份反思"
      onConfirm={() => retry.mutate(reflection.id)}
    >
      <CostWarning options={options} />
    </ConfirmAction>
  );
}

function ReflectionBody({ reflection }: { reflection: MemoryReflectionDetail }) {
  return (
    <div className="flex flex-col gap-5 px-card pb-card">
      {reflection.error_message !== null && <FailureNote message={reflection.error_message} />}
      {reflection.review_note !== null && (
        <p className="break-words whitespace-pre-wrap text-secondary">
          <span className="text-ink">審核的說明：</span>
          {reflection.review_note}
        </p>
      )}
      {reflection.report === null ? (
        reflection.status !== "failed" && <p className="text-muted">LLM 還沒有寫完。</p>
      ) : (
        <AgentReportView report={reflection.report} />
      )}
      <TranscriptView entries={reflection.transcript ?? []} />
      <DetailSection title="用量">
        <FactList
          facts={[
            { label: "LLM", value: describeModel(reflection) },
            ...listUsageFacts(reflection, reflection.max_total_tokens),
          ]}
        />
      </DetailSection>
      <RetryAction reflection={reflection} />
      <ReflectionReviewActions reflection={reflection} />
    </div>
  );
}

/** 一份反思：LLM 寫的內容，以及人工審核。 */
export function ReflectionCard({ summary }: { summary: MemoryReflection }) {
  const query = useReflection(summary.id);

  return (
    <ResourceCard
      aside={(reflection) => <StatusBadge {...presentReflection(reflection)} />}
      errorTitle="無法取得這份反思"
      onRetry={() => void query.refetch()}
      title={`反思 ${formatUtcMinute(summary.created_at)}`}
      view={toResourceView(query, "keep")}
    >
      {(reflection) =>
        reflection === null ? (
          <p className="px-card pb-card text-muted" role="status">
            正在讀取反思…
          </p>
        ) : (
          <ReflectionBody reflection={reflection} />
        )
      }
    </ResourceCard>
  );
}
