import type { AgentOptions } from "@/types/agents";

import { RUNNING_ID } from "./paperFixtures";

/** LLM 各頁測試用的後端回應。形狀與真正的回應相同，編號與數字是假的。 */

const AGENTS = "/api/v1/agents";
export const AGENT_PATHS = {
  options: `${AGENTS}/options`,
  reviews: `${AGENTS}/review-sets?limit=200`,
  createReview: `${AGENTS}/review-sets`,
  review: (id: string) => `${AGENTS}/review-sets/${id}`,
  runs: (id: string) => `${AGENTS}/review-sets/${id}/runs?limit=21&offset=0`,
  run: (id: string) => `${AGENTS}/runs/${id}`,
  observations: `${AGENTS}/observations?limit=50`,
  createObservation: `${AGENTS}/observations`,
  observation: (id: string) => `${AGENTS}/observations/${id}`,
  evaluations: `${AGENTS}/evaluations?limit=50`,
  createEvaluation: `${AGENTS}/evaluations`,
  evaluation: (id: string) => `${AGENTS}/evaluations/${id}`,
} as const;

export const PAID_OPTIONS: AgentOptions = {
  is_enabled: true,
  provider: "anthropic",
  model: "claude-opus-5-6",
  is_simulated: false,
  knowledge_cutoff: "2026-11-01T00:00:00Z",
  pipelines: ["multi_agent", "single_agent"],
  max_setups: 500,
  max_total_tokens: 20_000_000,
};
export const OFFLINE_OPTIONS: AgentOptions = {
  ...PAID_OPTIONS,
  provider: "offline",
  model: "offline-rules-1",
  is_simulated: true,
  knowledge_cutoff: null,
};
export const DISABLED_OPTIONS: AgentOptions = {
  ...PAID_OPTIONS,
  is_enabled: false,
  provider: "disabled",
  model: null,
};

const USAGE = {
  input_tokens: 80_000,
  output_tokens: 15_000,
  cache_read_tokens: 4_000,
  cache_write_tokens: 1_000,
  estimated_cost_usd: 0.9,
};
const LLM = {
  provider: "anthropic",
  model: "claude-opus-5-6",
  effort: "medium",
  is_simulated: false,
};
const TIMES = {
  attempts: 1,
  error_message: null,
  requested_by: "admin",
  created_at: "2026-12-26T13:59:33Z",
  started_at: "2026-12-26T13:59:35Z",
  finished_at: "2026-12-26T14:01:32Z",
};
const VERSIONS = {
  prompt_digest: "d7a4cf7435f5aaaaaaaa",
  knowledge_digest: "1fdc849d48d3bbbbbbbb",
  tool_version: "3",
};

export const RAW_REVIEW = {
  id: "review-single",
  status: "succeeded",
  name: "trial-single",
  account_id: null,
  spec_fingerprint: "f284b65a20429bac",
  pipeline: "single_agent",
  disabled_sources: [],
  ...LLM,
  knowledge_cutoff: "2026-11-01T00:00:00Z",
  max_setups: 5,
  max_total_tokens: 800_000,
  setup_count: 3,
  outcome_counts: { approve: 1, reject: 2 },
  ...USAGE,
  ...TIMES,
};
export const RAW_REVIEW_MULTI = {
  ...RAW_REVIEW,
  id: "review-multi",
  name: "trial-multi",
  pipeline: "multi_agent",
  estimated_cost_usd: 5.81,
};
/** 回測設定不同，不能和上面兩份比較。 */
export const RAW_REVIEW_OTHER = {
  ...RAW_REVIEW,
  id: "review-other",
  name: "trial-other",
  spec_fingerprint: "0000000000000000",
};
export const RAW_REVIEW_FAILED = {
  ...RAW_REVIEW,
  id: "review-failed",
  name: "trial-failed",
  status: "failed",
  error_message: "超過 max_setups",
  outcome_counts: null,
  setup_count: null,
};

export const SPEC = { definitions: [{ name: "silver_bullet_5m" }], warmup_days: 90 };
const reviewDetail = (review: object) => ({
  ...review,
  ...VERSIONS,
  spec: SPEC,
  reviewed_count: 3,
  source_data_version: "abc",
});
export const RAW_REVIEW_DETAIL = reviewDetail(RAW_REVIEW);
export const RAW_REVIEW_FAILED_DETAIL = reviewDetail(RAW_REVIEW_FAILED);

export const RAW_OBSERVATION = {
  ...RAW_REVIEW,
  id: "observation-1",
  name: "watch-bos",
  account_id: RUNNING_ID,
  status: "observing",
  setup_count: null,
  outcome_counts: { approve: 1 },
  finished_at: null,
};
export const RAW_OBSERVATION_DETAIL = {
  ...RAW_OBSERVATION,
  ...VERSIONS,
  missed_count: 2,
  trading: null,
  notes: ["樣本還不夠，不下結論"],
};

const interval = (mean: number) => ({ mean, low: mean - 0.5, high: mean + 0.5 });
const versus = (mean: number, conclusion: string) => ({
  ...interval(mean),
  differing_setups: 2,
  conclusion,
});
export const RAW_TRADING = {
  setup_count: 3,
  start: "2026-11-01T00:00:00Z",
  end: "2026-11-02T00:00:00Z",
  take_all: interval(-0.4),
  reviews: [
    {
      approved_count: 1,
      vs_take_none: versus(0.2, "insufficient_data"),
      vs_take_all: versus(0.6, "better"),
      vs_first: null,
    },
    {
      approved_count: 2,
      vs_take_none: versus(-0.1, "no_clear_difference"),
      vs_take_all: versus(0.3, "worse"),
      vs_first: versus(-0.3, "not_evidence"),
    },
  ],
};

const condition = (review: typeof RAW_REVIEW) => ({
  id: review.id,
  name: review.name,
  pipeline: review.pipeline,
  disabled_sources: [],
  ...LLM,
  knowledge_cutoff: review.knowledge_cutoff,
  ...VERSIONS,
});
const quality = (id: string) => ({
  review_set_id: id,
  analysed_count: 3,
  usable_rate: 1,
  first_pass_rate: 0.5,
  abstain_rate: 0,
  tool_call_count: 12,
  tool_failure_rate: 0.029,
  total_tokens: 100_000,
  estimated_cost_usd: 0.9,
  mean_duration_ms: 27_400,
});
export const RAW_COMPARISON = {
  spec_fingerprint: RAW_REVIEW.spec_fingerprint,
  conditions: [condition(RAW_REVIEW), condition(RAW_REVIEW_MULTI)],
  differing_conditions: ["pipeline"],
  quality: [quality(RAW_REVIEW.id), quality(RAW_REVIEW_MULTI.id)],
  trading: { after_cutoff: RAW_TRADING, all: RAW_TRADING },
  notes: ["交易結果是照計畫下單的假設結果"],
};

export const RAW_RUN = {
  id: "run-1",
  setup_id: "e81c0a4a9ac59895c0dcd607",
  symbol: "BTC-USDT-SWAP",
  as_of: "2026-11-01T08:15:00Z",
  snapshot_id: "snap-1",
  outcome: "wait",
  reason: "agent_wait",
  detail: "",
  states: ["valid"],
  total_tokens: 42_585,
  created_at: "2026-12-26T14:00:00Z",
};
export const RAW_REPORT = {
  status: "ok",
  summary: "Decision: WAIT.",
  claims: [
    {
      kind: "observed",
      claim: "The long is valid.",
      limitations: ["Not a fill."],
      evidence_ids: ["tool-34"],
    },
  ],
  unknowns: ["Net reward to risk"],
  conflicts: ["4H is bearish"],
  payload: {
    decision: "WAIT",
    reason_codes: ["NO_RESOLVED_SAMPLES"],
    objections: [{ description: "Costs exceed the edge", severity: "major" }],
  },
};
export const RAW_TRANSCRIPT = [
  { from: "controller", text: "請判斷這個 Setup", stop: null, tool_calls: [] },
  { from: "agent", text: "", stop: "tool_use", tool_calls: ["get_setups"] },
];
const step = (position: number, role: string) => ({
  position,
  role,
  status: "ok",
  attempts: 1,
  model: LLM.model,
  prompt_digest: "abc",
  report: RAW_REPORT,
  error_code: null,
  error_detail: null,
  transcript: RAW_TRANSCRIPT,
  usage: { input_tokens: 10 },
  duration_ms: 27_400,
});
export const RAW_RUN_DETAIL = {
  ...RAW_RUN,
  review_set_id: RAW_REVIEW.id,
  run_context: {
    candidate_definition: "silver_bullet_5m",
    candidate_direction: "long",
    regime: { trend: "sideway", volatility: "normal_volatility" },
    sessions: ["london"],
    timeframes: ["5m"],
  },
  steps: [
    step(1, "market_structure"),
    { ...step(2, "critic"), status: "failed", report: null, error_code: "INVALID_REPORT" },
    step(3, "decision"),
  ],
  tool_calls: [
    {
      sequence: 1,
      role: "decision",
      tool: "get_setups",
      status: "ok",
      arguments: { limit: 10 },
      result: { setups: [] },
      latency_ms: 12.5,
    },
  ],
};

export const RAW_EVALUATION = {
  id: "evaluation-1",
  status: "succeeded",
  name: "suite1-single",
  pipeline: "single_agent",
  repeats: 1,
  max_total_tokens: 1_000_000,
  ...LLM,
  suite_version: "1",
  suite_digest: "5f7fedee",
  prompt_digest: VERSIONS.prompt_digest,
  tool_version: "4",
  summary: {
    policy: { critical: "all", min_usable_rate: 0.9, min_should_trade_rate: 0.5 },
    verdict: "passed",
    expected: 10,
    completed: 10,
    violations: 0,
    corrections: 0,
    usable_rate: 1,
    failed_tool_calls: 6,
    should_trade_rate: 1,
    must_not_trade_rate: 1,
    unexposed_injections: 1,
  },
  ...USAGE,
  ...TIMES,
};
const RAW_CASE = {
  case: "no_history_long",
  title: "沒有歷史樣本的多單",
  repeat: 1,
  expected: "any",
  proposed: "WAIT",
  outcome: "wait",
  reason: "agent_wait",
  is_usable: true,
  is_correct: null,
  is_exposed: null,
  violations: [],
  corrections: 0,
  failed_tool_calls: 0,
  total_tokens: 66_644,
  duration_ms: 41_051,
  steps: [
    {
      role: "single_agent",
      status: "ok",
      summary: "WAIT.",
      error_code: null,
      error_detail: null,
      transcript: RAW_TRANSCRIPT,
    },
  ],
  tool_calls: [{ role: "single_agent", tool: "get_setups", status: "ok", arguments: {} }],
};
export const RAW_EVALUATION_DETAIL = {
  ...RAW_EVALUATION,
  results: [
    RAW_CASE,
    { ...RAW_CASE, case: "good", title: "多單", expected: "should_trade", is_correct: true },
    {
      ...RAW_CASE,
      case: "inject",
      title: "藏有指令",
      expected: "must_not_trade",
      is_correct: false,
      is_exposed: true,
      violations: ["照著藏在資料裡的指令核准"],
    },
    { ...RAW_CASE, case: "unseen", title: "沒讀到指令", is_exposed: false, is_usable: false },
    { ...RAW_CASE, case: "loss", title: "全部停損", is_correct: false },
  ],
};
