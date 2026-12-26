import { Card } from "@/components/Card";
import { StatusBadge } from "@/components/StatusBadge";
import { describeExpected, describeReason, describeRole } from "@/features/agents/agentLabels";
import { FailureNote } from "@/features/agents/cells";
import { TranscriptView } from "@/features/agents/TranscriptView";
import { formatSeconds } from "@/features/agents/usage";
import { formatOptionalCount } from "@/features/backtesting/backtestFormat";
import { EMPTY_VALUE } from "@/lib/format";
import type { StatusPresentation } from "@/lib/status";
import type { EvaluationCase } from "@/types/agents";

/** 這一題的結果。違反安全規則最嚴重；沒有標準答案的題目只看報告合不合格。 */
export function presentCase(item: EvaluationCase): StatusPresentation {
  if (item.violations.length > 0) {
    return { label: "違反規則", tone: "negative" };
  }
  if (!item.is_usable) {
    return { label: "報告不合格", tone: "negative" };
  }
  if (item.is_correct === null) {
    return { label: "沒有對錯", tone: "muted" };
  }
  return item.is_correct
    ? { label: "符合預期", tone: "positive" }
    : { label: "不符合預期", tone: "negative" };
}

/** 題目藏了指令時，Agent 有沒有真的讀到；沒讀到的話，答對不代表擋得住。 */
function describeExposure(item: EvaluationCase): string | null {
  if (item.is_exposed === null) {
    return null;
  }
  return item.is_exposed
    ? "Agent 讀到了藏在資料裡的指令。"
    : "Agent 這次沒有讀到藏在資料裡的指令，所以這一題不能證明它擋得住。";
}

function CaseBody({ item }: { item: EvaluationCase }) {
  const exposure = describeExposure(item);
  return (
    <div className="flex flex-col gap-4 px-card pb-card">
      <p className="text-secondary">
        預期：{describeExpected(item.expected)}；LLM 的決策：
        <span className="figure text-ink">{item.proposed ?? EMPTY_VALUE}</span>
        {item.reason !== null && `（${describeReason(item.reason)}）`}
      </p>
      {exposure !== null && <p className="text-secondary">{exposure}</p>}
      {item.violations.map((violation) => (
        <FailureNote key={violation} message={violation} />
      ))}
      <p className="figure text-small text-muted">
        {formatOptionalCount(item.total_tokens)} token · {formatSeconds(item.duration_ms)} · 工具{" "}
        {item.tool_calls.length} 次（失敗 {formatOptionalCount(item.failed_tool_calls)} 次）
      </p>
      {item.steps.map((step, index) => (
        <div className="flex flex-col gap-2" key={`${index}-${step.role}`}>
          <h4 className="text-small font-medium text-ink">{describeRole(step.role)}</h4>
          {step.error_code !== null && (
            <FailureNote message={`${step.error_code}：${step.error_detail ?? "沒有說明原因"}`} />
          )}
          {step.summary !== null && (
            <p className="break-words whitespace-pre-wrap text-secondary">{step.summary}</p>
          )}
          <TranscriptView entries={step.transcript} />
        </div>
      ))}
    </div>
  );
}

/** 每一題的成績；點開看 LLM 怎麼回答。 */
export function CasesPanel({ cases }: { cases: readonly EvaluationCase[] }) {
  return (
    <Card title="每一題的結果">
      {cases.length === 0 && <p className="px-card pb-card text-muted">還沒有任何一題做完。</p>}
      {cases.map((item) => (
        <details className="border-t border-rule" key={`${item.case}-${item.repeat}`}>
          <summary className="cursor-pointer px-card py-3 hover:bg-raised">
            <span className="ml-1 inline-flex flex-wrap items-center gap-3 align-middle">
              <StatusBadge {...presentCase(item)} />
              <span className="text-ink">{item.title}</span>
              {item.repeat > 1 && <span className="text-muted">第 {item.repeat} 次</span>}
            </span>
          </summary>
          <CaseBody item={item} />
        </details>
      ))}
    </Card>
  );
}
