import { z } from "zod";

/** `/api/v1/research` 的資料契約。 */

export const conditionSchema = z.object({
  feature: z.string(),
  op: z.enum(["gte", "lte", "eq"]),
  value: z.union([z.number(), z.string(), z.boolean()]),
});

const effectSchema = z.object({
  count: z.number().int(),
  hit_rate: z.number(),
  expected_rate: z.number(),
  difference: z.number(),
  low: z.number().nullable(),
  high: z.number().nullable(),
  p_value: z.number().nullable(),
});

/** 一組條件的成績。`difference` 是命中率的差（0.05 是 5 個百分點）。 */
export const variantResultSchema = z.object({
  verdict: z.string(),
  effect: effectSchema.nullable(),
  /** 比「不符合條件的同一種型態」好多少；沒有條件時是 null。 */
  improvement: effectSchema
    .pick({ difference: true, low: true, high: true, p_value: true })
    .nullable(),
  years: z.array(z.object({ year: z.number(), count: z.number(), difference: z.number() })),
  adjusted_p: z.number().nullable(),
  improvement_adjusted_p: z.number().nullable(),
  /** 沒有達到的標準；封存資料的驗收沒有這一項。 */
  failures: z.array(z.string()).default([]),
});

const jobSchema = z.object({
  id: z.string(),
  status: z.enum(["pending", "running", "succeeded", "failed"]),
  results: z.array(variantResultSchema).nullable(),
  error_message: z.string().nullable(),
  requested_by: z.string(),
  created_at: z.string(),
  started_at: z.string().nullable(),
  finished_at: z.string().nullable(),
});

export const experimentSchema = jobSchema.extend({
  name: z.string(),
  hypothesis: z.string(),
  pattern: z.string(),
  timeframe: z.string(),
  variants: z.array(z.array(conditionSchema)),
  trial_count: z.number().int(),
  digest: z.string(),
  candidate_count: z.number().int().nullable(),
});

export const holdoutRunSchema = jobSchema.extend({
  data_key: z.string(),
  candidates: z.array(
    z.object({
      experiment_id: z.string(),
      experiment_name: z.string(),
      pattern: z.string(),
      timeframe: z.string(),
      conditions: z.array(conditionSchema),
    }),
  ),
});

const featureSchema = z.object({
  key: z.string(),
  label: z.string(),
  description: z.string(),
  kind: z.enum(["number", "choice", "flag"]),
  low: z.number().nullable(),
  high: z.number().nullable(),
  choices: z.array(z.string()),
});

const dataWindowSchema = z.object({
  key: z.string(),
  label: z.string(),
  symbols: z.array(z.string()),
});

export const researchCatalogSchema = z.object({
  version: z.string(),
  patterns: z.array(z.object({ key: z.string(), label: z.string() })),
  timeframes: z.array(z.string()),
  features: z.array(featureSchema),
  policy: z.object({
    significance: z.number(),
    min_events: z.number(),
    min_holdout_events: z.number(),
    max_variants: z.number(),
    max_conditions: z.number(),
    max_trials: z.number(),
  }),
  development: dataWindowSchema,
  holdout: dataWindowSchema,
  is_holdout_used: z.boolean(),
  used_trials: z.number().int(),
  /** 已經登記、等新行情才檢驗的草案佔用的組數。 */
  reserved_trials: z.number().int(),
});

/** LLM 提出的草案。`blocked` 是程式檢查沒有通過，`registered` 是只登記、還沒檢驗。 */
export const proposalSchema = z.object({
  id: z.string(),
  status: z.enum(["pending", "running", "succeeded", "failed"]),
  review_status: z.enum(["draft", "blocked", "registered", "rejected"]).nullable(),
  focus: z.string().nullable(),
  model: z.string(),
  is_simulated: z.boolean(),
  proposal: z
    .object({
      title: z.string(),
      hypothesis: z.string(),
      mechanism: z.string(),
      rejection_criteria: z.string(),
      pattern: z.string(),
      timeframe: z.string(),
      variants: z.array(z.array(conditionSchema)),
    })
    .nullable(),
  problems: z.array(z.string()).nullable(),
  review_note: z.string().nullable(),
  reviewed_at: z.string().nullable(),
  error_message: z.string().nullable(),
  created_at: z.string(),
});

export type Condition = z.infer<typeof conditionSchema>;
export type VariantResult = z.infer<typeof variantResultSchema>;
export type Experiment = z.infer<typeof experimentSchema>;
export type HoldoutRun = z.infer<typeof holdoutRunSchema>;
export type ResearchFeature = z.infer<typeof featureSchema>;
export type ResearchCatalog = z.infer<typeof researchCatalogSchema>;
export type Proposal = z.infer<typeof proposalSchema>;

export interface ProposalReview {
  id: string;
  action: "register" | "reject";
  note: string | null;
}

export interface ExperimentRequest {
  name: string;
  hypothesis: string;
  pattern: string;
  timeframe: string;
  variants: Condition[][];
}
