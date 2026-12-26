import { z } from "zod";

/** 知識庫的 API 型別，對應 backend/app/schemas/knowledge.py。 */

/** 匯入之後等待審核；核准才會被檢索；撤回之後紀錄保留，但不再被檢索。 */
export const knowledgeStatusSchema = z.enum(["pending", "approved", "revoked"]);

export const knowledgeSourceSchema = z.object({
  id: z.string(),
  slug: z.string(),
  version: z.string(),
  title: z.string(),
  author: z.string(),
  license: z.string(),
  permitted_uses: z.array(z.string()),
  temporal_policy: z.string(),
  available_at: z.string(),
  content_hash: z.string(),
  /** 匯入時清理掉的東西；有內容時要仔細審核。 */
  findings: z.array(z.string()),
  status: knowledgeStatusSchema,
  created_by: z.string(),
  created_at: z.string(),
  reviewed_by: z.string().nullable(),
  reviewed_at: z.string().nullable(),
  revoked_at: z.string().nullable(),
});

export const knowledgeChunkSchema = z.object({
  chunk_key: z.string(),
  position: z.number().int(),
  heading: z.string(),
  content: z.string(),
  line_start: z.number().int(),
  line_end: z.number().int(),
});

export const knowledgeSourceDetailSchema = knowledgeSourceSchema.extend({
  chunks: z.array(knowledgeChunkSchema),
});

export const knowledgeHitSchema = z.object({
  chunk_id: z.string(),
  source_id: z.string(),
  source_title: z.string(),
  source_version: z.string(),
  heading: z.string(),
  content: z.string(),
  score: z.number(),
});

export type KnowledgeStatus = z.infer<typeof knowledgeStatusSchema>;
export type KnowledgeSource = z.infer<typeof knowledgeSourceSchema>;
export type KnowledgeSourceDetail = z.infer<typeof knowledgeSourceDetailSchema>;
export type KnowledgeHit = z.infer<typeof knowledgeHitSchema>;
export type PermittedUse = "retrieval" | "training";
export type TemporalPolicy = "static_definition" | "dated";

export interface KnowledgeSourceRequest {
  slug: string;
  version: string;
  title: string;
  author: string;
  license: string;
  permitted_uses: PermittedUse[];
  temporal_policy: TemporalPolicy;
  available_at: string;
  content: string;
}
