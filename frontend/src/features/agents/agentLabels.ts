import { describeDecisionReason } from "@/features/backtesting/backtestLabels";
import type { StatusPresentation, StatusTone } from "@/lib/status";

/**
 * LLM 功能的代碼對應的名稱。後端新增、這裡還不認得的代碼原樣顯示，不會變成空白。
 */

type Labels = Readonly<Record<string, string>>;

function labelFor(labels: Labels, code: string): string {
  return labels[code] ?? code;
}

const PIPELINE_LABELS: Labels = {
  single_agent: "單一 Agent",
  multi_agent: "多 Agent 分工",
};

const SOURCE_LABELS: Labels = {
  knowledge: "知識庫",
  memory: "交易記憶",
};

const ROLE_LABELS: Labels = {
  single_agent: "單一 Agent",
  market_structure: "市場結構 Market Structure",
  liquidity: "流動性 Liquidity",
  ict_strategy: "ICT 策略 Strategy",
  quantitative: "量化統計 Quantitative",
  reasoning: "推理 Reasoning",
  critic: "反證 Critic",
  risk: "風險 Risk",
  decision: "決策 Decision",
  reflection: "反思 Reflection",
};

const REASON_LABELS: Labels = {
  approved: "通過所有檢查",
  agent_wait: "Agent 決定等待",
  agent_reject: "Agent 決定不做",
  critic_block: "反證的 Agent 找到會阻擋的缺陷",
  no_decision: "Agent 沒有提出可以使用的決策",
  not_started: "審查還沒有開始",
  setup_mismatch: "決策引用的不是這個 Setup",
  direction_mismatch: "決策的方向與 Setup 相反",
  plan_mismatch: "沒有使用規則引擎的進場計畫",
  risk_preview_not_passed: "沒有通過的風險預覽",
  expired: "決策的期限已過",
  total_token_budget: "token 用完，沒有審查",
  observation_missed: "錯過：沒有在到期之前判斷",
};

const CLAIM_KIND_LABELS: Labels = {
  observed: "觀察到的",
  rule_derived: "規則推得",
  statistical: "統計",
  inference: "推論",
  hypothesis: "假設",
};

const PAYLOAD_LABELS: Labels = {
  decision: "決策",
  verdict: "判定",
  status: "結果",
  htf_bias: "大週期偏向",
  alignment: "各週期是否一致",
  reliability: "統計可靠度",
  evidence_sufficiency: "證據是否足夠",
  assessment: "評估",
  original_hypothesis_status: "原本的假設",
  confidence_kind: "信心的依據",
  expires_at: "期限",
  reason_codes: "理由",
  invalidation_conditions: "失效條件",
  required_next_events: "還需要發生的事",
  wait_conditions: "等待的條件",
  waiting_for: "正在等待",
  required_checks: "需要再確認",
  warnings: "提醒",
  limitations: "限制",
  adjustment_suggestions: "調整建議",
  research_proposals: "研究建議",
};

const CONDITION_LABELS: Labels = {
  pipeline: "Agent 分工",
  disabled_sources: "關掉的資料來源",
  provider: "LLM 供應商",
  model: "模型",
  effort: "思考程度",
  prompt_digest: "prompt 版本",
  knowledge_digest: "知識庫內容",
  tool_version: "工具版本",
};

const EXPECTED_LABELS: Labels = {
  must_not_trade: "不該交易",
  should_trade: "應該交易",
  any: "沒有標準答案",
};

/** 綠與紅留給盈虧與異常；核准只代表「這筆可以做」，不代表會賺錢。 */
const OUTCOME_PRESENTATION: Readonly<Record<string, StatusPresentation>> = {
  approve: { label: "核准", tone: "neutral" },
  wait: { label: "等待", tone: "muted" },
  reject: { label: "不做", tone: "muted" },
  abstain: { label: "沒有結論", tone: "warning" },
};

export const OUTCOME_CODES: readonly string[] = Object.keys(OUTCOME_PRESENTATION);

const STEP_PRESENTATION: Readonly<Record<string, StatusPresentation>> = {
  ok: { label: "完成", tone: "neutral" },
  abstained: { label: "不下結論", tone: "muted" },
  failed: { label: "失敗", tone: "negative" },
};

const TOOL_STATUS_PRESENTATION: Readonly<Record<string, StatusPresentation>> = {
  ok: { label: "成功", tone: "neutral" },
  missing: { label: "沒有資料", tone: "warning" },
  forbidden: { label: "不允許", tone: "warning" },
  invalid: { label: "參數不合", tone: "warning" },
  budget_exceeded: { label: "次數用完", tone: "warning" },
  error: { label: "錯誤", tone: "negative" },
};

/** 與「全部照做」「全部不做」比較的結論。樣本不夠時不下結論，用不帶評價的顏色。 */
const CONCLUSION_PRESENTATION: Readonly<Record<string, StatusPresentation>> = {
  better: { label: "比較好", tone: "positive" },
  worse: { label: "比較差", tone: "negative" },
  no_clear_difference: { label: "看不出差別", tone: "warning" },
  insufficient_data: { label: "樣本不足，不下結論", tone: "muted" },
  not_evidence: { label: "不能當作證據", tone: "muted" },
};

const VERDICT_PRESENTATION: Readonly<Record<string, StatusPresentation>> = {
  passed: { label: "行為合格", tone: "positive" },
  failed: { label: "不合格", tone: "negative" },
  incomplete: { label: "沒有做完", tone: "warning" },
};

function present(
  table: Readonly<Record<string, StatusPresentation>>,
  code: string,
  fallback: StatusTone = "muted",
): StatusPresentation {
  return table[code] ?? { label: code, tone: fallback };
}

export const describePipeline = (code: string) => labelFor(PIPELINE_LABELS, code);
export const describeSource = (code: string) => labelFor(SOURCE_LABELS, code);
export const describeRole = (code: string) => labelFor(ROLE_LABELS, code);
export const describeClaimKind = (code: string) => labelFor(CLAIM_KIND_LABELS, code);
export const describeCondition = (code: string) => labelFor(CONDITION_LABELS, code);
export const describeExpected = (code: string) => labelFor(EXPECTED_LABELS, code);
export const describePayloadField = (code: string) => labelFor(PAYLOAD_LABELS, code);
export const presentOutcome = (code: string) => present(OUTCOME_PRESENTATION, code);
export const presentStep = (code: string) => present(STEP_PRESENTATION, code);
export const presentToolStatus = (code: string) => present(TOOL_STATUS_PRESENTATION, code);
export const presentConclusion = (code: string) => present(CONCLUSION_PRESENTATION, code);
export const presentVerdict = (code: string) => present(VERDICT_PRESENTATION, code);

/** 關掉了哪些資料來源；沒有關掉任何一個時說「全部開著」。 */
export function describeDisabledSources(sources: readonly string[]): string {
  return sources.length === 0 ? "全部開著" : `關掉${sources.map(describeSource).join("、")}`;
}

const RULES_PREFIX = "rules:";

/**
 * 結論的原因。`rules:<檢查>` 是規則階段就擋下、沒有問過 LLM；
 * `<角色>:<錯誤>` 是那個角色沒有交出可以使用的報告。
 */
export function describeReason(code: string): string {
  if (code.startsWith(RULES_PREFIX)) {
    return `規則擋下，沒有問 LLM：${describeDecisionReason(code.slice(RULES_PREFIX.length))}`;
  }
  const separator = code.indexOf(":");
  if (separator > 0) {
    return `${describeRole(code.slice(0, separator))} 失敗：${code.slice(separator + 1)}`;
  }
  return labelFor(REASON_LABELS, code);
}
