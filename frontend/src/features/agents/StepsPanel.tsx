import { Card } from "@/components/Card";
import { StatusBadge } from "@/components/StatusBadge";
import { formatCount } from "@/lib/format";
import type { AgentStep } from "@/types/agents";

import { AgentReportView } from "./AgentReportView";
import { describeRole, presentStep } from "./agentLabels";
import { FailureNote } from "./cells";
import { TranscriptView } from "./TranscriptView";
import { formatSeconds } from "./usage";

function describeStepCost(step: AgentStep): string {
  const tokens = Object.values(step.usage).reduce((total, value) => total + value, 0);
  const retries = step.attempts > 1 ? ` · 報告被退回重寫 ${step.attempts - 1} 次` : "";
  return `${formatCount(tokens)} token · ${formatSeconds(step.duration_ms)}${retries}`;
}

function StepBody({ step }: { step: AgentStep }) {
  return (
    <div className="flex flex-col gap-5 px-card pb-card">
      <p className="figure text-small text-muted">{describeStepCost(step)}</p>
      {step.error_code !== null && (
        <FailureNote message={`${step.error_code}：${step.error_detail ?? "沒有說明原因"}`} />
      )}
      {step.report === null ? (
        <p className="text-muted">這個角色沒有交出有效的報告。</p>
      ) : (
        <AgentReportView report={step.report} />
      )}
      <TranscriptView entries={step.transcript} />
    </div>
  );
}

type StepsPanelProps = {
  steps: readonly AgentStep[];
};

/**
 * 每個角色的報告。只有最後一個（下決定的那一個）預設展開：多 Agent 有八份，全部展開會很長。
 */
export function StepsPanel({ steps }: StepsPanelProps) {
  if (steps.length === 0) {
    return (
      <Card title="Agent 的報告">
        <p className="px-card pb-card text-muted">這個 Setup 沒有問過 LLM，所以沒有報告。</p>
      </Card>
    );
  }
  return (
    <Card title="Agent 的報告">
      {steps.map((step, index) => (
        <details
          className="border-t border-rule"
          key={step.position}
          open={index === steps.length - 1}
        >
          <summary className="cursor-pointer px-card py-3 hover:bg-raised">
            <span className="ml-1 inline-flex flex-wrap items-center gap-3 align-middle">
              <span className="font-medium text-ink">{describeRole(step.role)}</span>
              <StatusBadge {...presentStep(step.status)} />
            </span>
          </summary>
          <StepBody step={step} />
        </details>
      ))}
    </Card>
  );
}
