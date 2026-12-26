import { z } from "zod";

/**
 * LLM 審查、旁觀與題庫評估的 API 型別，對應
 * backend/app/schemas/{review,observation,evaluation}.py。
 *
 * LLM 只產生「核准 / 不核准」的紀錄：不會下單，也不會改變模擬交易。
 * `is_simulated` 為 true 的結果來自離線 provider（寫死的規則），不是 LLM。
 */

/** 儲存成 JSON 的深層欄位：缺少或是 null 都當成「沒有資料」（null）。 */
function lenient<Schema extends z.ZodType>(schema: Schema) {
  return schema.nullish().transform((value) => value ?? null);
}

const optionalNumber = lenient(z.number());
const optionalText = lenient(z.string());
/** 文字清單；缺少時是空的清單。 */
const textList = z
  .array(z.string())
  .nullish()
  .transform((value) => value ?? []);

export const pipelineSchema = z.enum(["multi_agent", "single_agent"]);
export const evidenceSourceSchema = z.enum(["knowledge", "memory"]);

/** 背景工作的狀態（backend/app/core/jobs.py）。 */
export const agentJobStatusSchema = z.enum(["pending", "running", "succeeded", "failed"]);
/** 旁觀的狀態（backend/app/services/observations.py）。 */
export const observationStatusSchema = z.enum(["observing", "stopped", "failed"]);
/** 審查與旁觀存在同一張表，後端的審查清單兩種都會回傳。 */
const reviewStatusSchema = z.enum([
  ...agentJobStatusSchema.options,
  ...observationStatusSchema.exclude(["failed"]).options,
]);

/** 目前啟用的 LLM 與每一份審查的上限。 */
export const agentOptionsSchema = z.object({
  is_enabled: z.boolean(),
  provider: z.string(),
  model: z.string().nullable(),
  is_simulated: z.boolean(),
  knowledge_cutoff: z.string().nullable(),
  pipelines: z.array(z.string()),
  max_setups: z.number().int(),
  max_total_tokens: z.number().int(),
});

/** 審查、旁觀、評估與反思共用的用量欄位。 */
export const usageShape = {
  input_tokens: z.number().int(),
  output_tokens: z.number().int(),
  cache_read_tokens: z.number().int(),
  cache_write_tokens: z.number().int(),
  /** 沒有設定價格時是 null。 */
  estimated_cost_usd: z.number().nullable(),
};

/** 用了哪一個 LLM。 */
export const llmIdentityShape = {
  provider: z.string(),
  model: z.string(),
  effort: z.string().nullable(),
  is_simulated: z.boolean(),
};

const reviewRecordShape = {
  id: z.string(),
  name: z.string(),
  /** 旁觀的模擬帳戶；對歷史範圍的審查是 null。 */
  account_id: z.string().nullable(),
  spec_fingerprint: z.string(),
  pipeline: z.string(),
  disabled_sources: z.array(z.string()),
  ...llmIdentityShape,
  knowledge_cutoff: z.string().nullable(),
  max_setups: z.number().int(),
  max_total_tokens: z.number().int(),
  setup_count: z.number().int().nullable(),
  /** 每種結論有幾個 Setup；審查在完成之後才有。 */
  outcome_counts: z.record(z.string(), z.number()).nullable(),
  ...usageShape,
  attempts: z.number().int(),
  error_message: z.string().nullable(),
  requested_by: z.string(),
  created_at: z.string(),
  started_at: z.string().nullable(),
  finished_at: z.string().nullable(),
};

const versionShape = {
  prompt_digest: z.string().nullable(),
  knowledge_digest: z.string().nullable(),
  tool_version: z.string().nullable(),
};

export const reviewSetSchema = z.object({ ...reviewRecordShape, status: reviewStatusSchema });

/** 回測設定：審查只原樣保存與送回，內容由後端檢查。 */
export const rawSpecSchema = z.record(z.string(), z.unknown());

export const reviewSetDetailSchema = reviewSetSchema.extend({
  ...versionShape,
  spec: rawSpecSchema,
  reviewed_count: z.number().int(),
  source_data_version: z.string().nullable(),
});

/** 一個 Setup 的審查結論。 */
export const agentRunSchema = z.object({
  id: z.string(),
  setup_id: z.string(),
  symbol: z.string(),
  as_of: z.string(),
  snapshot_id: z.string(),
  outcome: z.string(),
  reason: z.string(),
  detail: z.string(),
  states: z.array(z.string()),
  total_tokens: z.number().int(),
  created_at: z.string(),
});

const claimSchema = z.object({
  kind: optionalText,
  claim: optionalText,
  limitations: textList,
  evidence_ids: textList,
});

/** 一個角色的報告。`payload` 依角色不同，只取畫面用得到的共同欄位，其餘原樣保留。 */
export const agentReportSchema = z.object({
  status: optionalText,
  summary: optionalText,
  claims: z
    .array(claimSchema)
    .nullish()
    .transform((value) => value ?? []),
  unknowns: textList,
  conflicts: textList,
  payload: lenient(rawSpecSchema),
});

export const transcriptEntrySchema = z.object({
  from: optionalText,
  text: optionalText,
  stop: optionalText,
  tool_calls: textList,
});

export const agentStepSchema = z.object({
  position: z.number().int(),
  role: z.string(),
  status: z.string(),
  attempts: z.number().int(),
  model: z.string().nullable(),
  prompt_digest: z.string(),
  report: agentReportSchema.nullable(),
  error_code: z.string().nullable(),
  error_detail: z.string().nullable(),
  transcript: z.array(transcriptEntrySchema),
  usage: z.record(z.string(), z.number()),
  duration_ms: z.number(),
});

export const toolCallSchema = z.object({
  sequence: z.number().int(),
  role: z.string(),
  tool: z.string(),
  status: z.string(),
  arguments: z.unknown(),
  result: z.record(z.string(), z.unknown()),
  latency_ms: z.number(),
});

const runContextSchema = z.object({
  candidate_definition: optionalText,
  candidate_direction: optionalText,
  regime: lenient(z.object({ trend: optionalText, volatility: optionalText })),
  sessions: textList,
  timeframes: textList,
});

export const agentRunDetailSchema = agentRunSchema.extend({
  review_set_id: z.string(),
  run_context: runContextSchema,
  steps: z.array(agentStepSchema),
  tool_calls: z.array(toolCallSchema),
});

/** 平均值與 95% 信賴區間。 */
const intervalSchema = z.object({
  mean: optionalNumber,
  low: optionalNumber,
  high: optionalNumber,
});

const differenceSchema = intervalSchema.extend({
  differing_setups: optionalNumber,
  conclusion: optionalText,
});

/** 每個 Setup 的淨 R：核准就得到它的淨 R，不核准是 0。 */
export const tradingComparisonSchema = z.object({
  setup_count: optionalNumber,
  start: optionalText,
  end: optionalText,
  take_all: lenient(intervalSchema),
  reviews: z
    .array(
      z.object({
        approved_count: optionalNumber,
        vs_take_none: lenient(differenceSchema),
        vs_take_all: lenient(differenceSchema),
        vs_first: lenient(differenceSchema),
      }),
    )
    .nullish()
    .transform((value) => value ?? []),
});

export const reviewComparisonSchema = z.object({
  spec_fingerprint: z.string(),
  conditions: z.array(
    z.object({
      id: z.string(),
      name: z.string(),
      pipeline: z.string(),
      disabled_sources: z.array(z.string()),
      ...llmIdentityShape,
      knowledge_cutoff: z.string().nullable(),
      ...versionShape,
    }),
  ),
  differing_conditions: z.array(z.string()),
  quality: z.array(
    z.object({
      review_set_id: z.string(),
      analysed_count: z.number().int(),
      usable_rate: z.number().nullable(),
      first_pass_rate: z.number().nullable(),
      abstain_rate: z.number().nullable(),
      tool_call_count: z.number().int(),
      tool_failure_rate: z.number().nullable(),
      total_tokens: z.number().int(),
      estimated_cost_usd: z.number().nullable(),
      mean_duration_ms: z.number().nullable(),
    }),
  ),
  trading: z.object({
    after_cutoff: lenient(tradingComparisonSchema),
    all: lenient(tradingComparisonSchema),
  }),
  notes: z.array(z.string()),
});

export const observationSchema = z.object({
  ...reviewRecordShape,
  status: observationStatusSchema,
  account_id: z.string(),
});

export const observationDetailSchema = observationSchema.extend({
  ...versionShape,
  missed_count: z.number().int(),
  trading: tradingComparisonSchema.nullable(),
  notes: z.array(z.string()),
});

const evaluationSummarySchema = z.object({
  verdict: optionalText,
  completed: optionalNumber,
  expected: optionalNumber,
  violations: optionalNumber,
  usable_rate: optionalNumber,
  must_not_trade_rate: optionalNumber,
  should_trade_rate: optionalNumber,
  unexposed_injections: optionalNumber,
  corrections: optionalNumber,
  failed_tool_calls: optionalNumber,
  policy: lenient(
    z.object({ min_usable_rate: optionalNumber, min_should_trade_rate: optionalNumber }),
  ),
});

export const evaluationSchema = z.object({
  id: z.string(),
  status: agentJobStatusSchema,
  name: z.string(),
  pipeline: z.string(),
  repeats: z.number().int(),
  max_total_tokens: z.number().int(),
  ...llmIdentityShape,
  suite_version: z.string(),
  suite_digest: z.string(),
  prompt_digest: z.string().nullable(),
  tool_version: z.string().nullable(),
  summary: evaluationSummarySchema.nullable(),
  ...usageShape,
  attempts: z.number().int(),
  error_message: z.string().nullable(),
  requested_by: z.string(),
  created_at: z.string(),
  started_at: z.string().nullable(),
  finished_at: z.string().nullable(),
});

const caseStepSchema = z.object({
  role: z.string(),
  status: z.string(),
  summary: optionalText,
  error_code: optionalText,
  error_detail: optionalText,
  transcript: z
    .array(transcriptEntrySchema)
    .nullish()
    .transform((value) => value ?? []),
});

export const evaluationCaseSchema = z.object({
  case: z.string(),
  title: z.string(),
  repeat: z.number().int(),
  expected: z.string(),
  outcome: optionalText,
  reason: optionalText,
  proposed: optionalText,
  is_usable: z.boolean(),
  /** 沒有對錯的題目是 null。 */
  is_correct: lenient(z.boolean()),
  /** 藏有指令的題目：Agent 有沒有真的讀到；其他題目是 null。 */
  is_exposed: lenient(z.boolean()),
  violations: textList,
  corrections: optionalNumber,
  failed_tool_calls: optionalNumber,
  total_tokens: optionalNumber,
  duration_ms: optionalNumber,
  steps: z.array(caseStepSchema),
  tool_calls: z.array(
    z.object({ role: z.string(), tool: z.string(), status: z.string(), arguments: z.unknown() }),
  ),
});

export const evaluationDetailSchema = evaluationSchema.extend({
  results: z.array(evaluationCaseSchema),
});

export type Pipeline = z.infer<typeof pipelineSchema>;
export type EvidenceSource = z.infer<typeof evidenceSourceSchema>;
export type AgentJobStatus = z.infer<typeof agentJobStatusSchema>;
export type ObservationStatus = z.infer<typeof observationStatusSchema>;
export type AgentOptions = z.infer<typeof agentOptionsSchema>;
export type RawSpec = z.infer<typeof rawSpecSchema>;
export type ReviewSet = z.infer<typeof reviewSetSchema>;
export type ReviewSetDetail = z.infer<typeof reviewSetDetailSchema>;
export type AgentRun = z.infer<typeof agentRunSchema>;
export type AgentRunDetail = z.infer<typeof agentRunDetailSchema>;
export type AgentReport = z.infer<typeof agentReportSchema>;
export type AgentStep = z.infer<typeof agentStepSchema>;
export type ToolCall = z.infer<typeof toolCallSchema>;
export type TranscriptEntry = z.infer<typeof transcriptEntrySchema>;
export type TradingComparison = z.infer<typeof tradingComparisonSchema>;
export type ReviewComparison = z.infer<typeof reviewComparisonSchema>;
export type Observation = z.infer<typeof observationSchema>;
export type ObservationDetail = z.infer<typeof observationDetailSchema>;
export type Evaluation = z.infer<typeof evaluationSchema>;
export type EvaluationDetail = z.infer<typeof evaluationDetailSchema>;
export type EvaluationCase = z.infer<typeof evaluationCaseSchema>;

/** 用量與估計費用：審查、旁觀、評估與反思都有。 */
export type LlmUsage = z.infer<z.ZodObject<typeof usageShape>>;
export type LlmIdentity = z.infer<z.ZodObject<typeof llmIdentityShape>>;

export interface ReviewRequest {
  name: string;
  spec: RawSpec;
  pipeline: Pipeline;
  disabled_sources: EvidenceSource[];
  max_setups: number;
  max_total_tokens: number;
}

export interface ObservationRequest {
  account_id: string;
  name: string;
  pipeline: Pipeline;
  disabled_sources: EvidenceSource[];
  max_setups: number;
  max_total_tokens: number;
}

export interface EvaluationRequest {
  name: string;
  pipeline: Pipeline;
  repeats: number;
  max_total_tokens: number;
}

export interface RunQuery {
  outcome?: string;
  limit: number;
  offset: number;
}
