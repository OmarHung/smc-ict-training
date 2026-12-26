import { z } from "zod";

import {
  agentJobStatusSchema,
  agentReportSchema,
  llmIdentityShape,
  transcriptEntrySchema,
  usageShape,
} from "./agents";
import { tradeSetupSchema } from "./backtest";
import { paperCheckSchema } from "./paperTrading";

/** 交易記憶的 API 型別，對應 backend/app/schemas/memory.py。 */

/** 反思的審核狀態；還沒有完成的反思是 null。 */
export const reflectionReviewStatusSchema = z.enum(["draft", "approved", "rejected", "revoked"]);

export const memoryEpisodeSchema = z.object({
  id: z.string(),
  /** review：LLM 審查；paper：模擬交易。 */
  origin: z.string(),
  agent_run_id: z.string().nullable(),
  account_id: z.string().nullable(),
  setup_id: z.string(),
  symbol: z.string(),
  definition: z.string(),
  timeframe: z.string(),
  direction: z.string(),
  trend: z.string().nullable(),
  volatility: z.string().nullable(),
  sessions: z.array(z.string()),
  decision: z.string(),
  decision_reason: z.string(),
  decision_at: z.string(),
  /** 結果成為已知的時刻；更早的分析查不到這個案例。 */
  available_at: z.string(),
  outcome: z.string(),
  net_r: z.number().nullable(),
  is_hypothetical: z.boolean(),
  is_simulated: z.boolean(),
  created_at: z.string(),
});

export const memoryReflectionSchema = z.object({
  id: z.string(),
  episode_id: z.string(),
  status: agentJobStatusSchema,
  review_status: reflectionReviewStatusSchema.nullable(),
  ...llmIdentityShape,
  max_total_tokens: z.number().int(),
  ...usageShape,
  attempts: z.number().int(),
  error_message: z.string().nullable(),
  requested_by: z.string(),
  created_at: z.string(),
  started_at: z.string().nullable(),
  finished_at: z.string().nullable(),
  review_note: z.string().nullable(),
  reviewed_by: z.string().nullable(),
  reviewed_at: z.string().nullable(),
  revoked_at: z.string().nullable(),
});

export const memoryReflectionDetailSchema = memoryReflectionSchema.extend({
  prompt_digest: z.string().nullable(),
  report: agentReportSchema.nullable(),
  transcript: z.array(transcriptEntrySchema).nullable(),
});

const jsonRecordSchema = z.record(z.string(), z.unknown());

/** 決策當時的紀錄。審查的案例沒有逐項檢查；讀不懂的部分當作沒有，不影響整個案例。 */
const originalSchema = z.looseObject({
  setup: tradeSetupSchema.nullish().catch(null),
  checks: z.array(paperCheckSchema).nullish().catch(null),
  risk_checks: z.array(paperCheckSchema).nullish().catch(null),
});

export const memoryEpisodeDetailSchema = memoryEpisodeSchema.extend({
  definition_version: z.string(),
  /** 決策當時的紀錄，不含之後才知道的事。 */
  original: originalSchema,
  result: jsonRecordSchema,
  versions: jsonRecordSchema,
  reflections: z.array(memoryReflectionSchema),
});

const memoryHitSchema = z.object({
  memory_id: z.string(),
  origin: z.string(),
  instrument: z.string(),
  setup_type: z.string(),
  timeframe: z.string(),
  direction: z.string(),
  decision: z.string(),
  decision_at: z.string(),
  outcome: z
    .string()
    .nullish()
    .transform((value) => value ?? null),
  net_r: z
    .number()
    .nullish()
    .transform((value) => value ?? null),
});

export const memorySearchSchema = z.object({
  episodes: z.array(memoryHitSchema),
  /** 全部符合條件的案例的統計，不只是列出來的。 */
  summary: z.object({
    matched_count: z.number(),
    resolved_trades: z
      .number()
      .nullish()
      .transform((value) => value ?? null),
    wins: z
      .number()
      .nullish()
      .transform((value) => value ?? null),
    average_net_r: z
      .number()
      .nullish()
      .transform((value) => value ?? null),
  }),
});

export type ReflectionReviewStatus = z.infer<typeof reflectionReviewStatusSchema>;
export type MemoryEpisode = z.infer<typeof memoryEpisodeSchema>;
export type MemoryEpisodeDetail = z.infer<typeof memoryEpisodeDetailSchema>;
export type MemoryReflection = z.infer<typeof memoryReflectionSchema>;
export type MemoryReflectionDetail = z.infer<typeof memoryReflectionDetailSchema>;
export type MemorySearchResult = z.infer<typeof memorySearchSchema>;
export type MemoryHit = MemorySearchResult["episodes"][number];

export interface EpisodeQuery {
  origin?: string;
  definition?: string;
  limit: number;
  offset: number;
}
