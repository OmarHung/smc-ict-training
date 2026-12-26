import { compactErrors, parseCountInput, validateJobName, type FieldErrors } from "@/lib/formInput";
import type { EvaluationRequest, Pipeline } from "@/types/agents";

const DEFAULT_MAX_TOKENS = 1_000_000;
/** 後端的上限（evaluation_jobs.MAX_REPEATS）。 */
export const MAX_REPEATS = 5;

export interface EvaluationFormValues {
  name: string;
  pipeline: Pipeline;
  repeats: string;
  maxTokens: string;
}

export const INITIAL_EVALUATION_VALUES: EvaluationFormValues = {
  name: "",
  pipeline: "single_agent",
  repeats: "1",
  maxTokens: String(DEFAULT_MAX_TOKENS),
};

type Field = "name" | "repeats" | "maxTokens";

export interface EvaluationFormResult {
  request: EvaluationRequest | null;
  errors: FieldErrors<Field>;
}

/** token 的上限由後端的設定決定，超過時後端會說明；這裡只檢查是不是正整數。 */
export function readEvaluationForm(values: EvaluationFormValues): EvaluationFormResult {
  const repeats = parseCountInput(values.repeats, 1, MAX_REPEATS);
  const maxTokens = parseCountInput(values.maxTokens, 1, Number.MAX_SAFE_INTEGER);
  const errors = compactErrors<Field>({
    name: validateJobName(values.name),
    repeats: repeats.error,
    maxTokens: maxTokens.value === null ? "請填大於 0 的整數。" : undefined,
  });
  if (Object.keys(errors).length > 0 || repeats.value === null || maxTokens.value === null) {
    return { request: null, errors };
  }
  return {
    request: {
      name: values.name.trim(),
      pipeline: values.pipeline,
      repeats: repeats.value,
      max_total_tokens: maxTokens.value,
    },
    errors,
  };
}
