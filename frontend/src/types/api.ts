import { z } from "zod";

/** 後端所有回應共用的 envelope。schema 是唯一來源，型別由它推導。 */
export const apiErrorBodySchema = z.object({
  code: z.string(),
  message: z.string(),
  details: z.unknown().optional(),
});

export const apiEnvelopeSchema = z.object({
  success: z.boolean(),
  data: z.unknown(),
  error: apiErrorBodySchema.nullable(),
  meta: z.record(z.string(), z.unknown()).nullable(),
});

export type ApiErrorBody = z.infer<typeof apiErrorBodySchema>;

export interface ApiEnvelope<T> {
  success: boolean;
  data: T | null;
  error: ApiErrorBody | null;
  meta: Record<string, unknown> | null;
}
