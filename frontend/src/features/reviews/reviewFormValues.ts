import { compactErrors, parseCountInput, validateJobName, type FieldErrors } from "@/lib/formInput";
import type { ReviewFromBacktest } from "@/hooks/useAgents";
import type { AgentOptions, EvidenceSource, Pipeline } from "@/types/agents";

/** 故意設得比後端的預設值（100 個、500 萬）小：第一次試跑不應該花很多錢。 */
const DEFAULT_MAX_SETUPS = 10;
const DEFAULT_MAX_TOKENS = 1_000_000;

export interface ReviewFormValues {
  backtestId: string;
  name: string;
  pipeline: Pipeline;
  disabledSources: EvidenceSource[];
  maxSetups: string;
  maxTokens: string;
}

export const INITIAL_REVIEW_VALUES: ReviewFormValues = {
  backtestId: "",
  name: "",
  pipeline: "single_agent",
  disabledSources: [],
  maxSetups: String(DEFAULT_MAX_SETUPS),
  maxTokens: String(DEFAULT_MAX_TOKENS),
};

type Field = "backtestId" | "name" | "maxSetups" | "maxTokens";
type Limits = Pick<AgentOptions, "max_setups" | "max_total_tokens">;

export interface ReviewFormResult {
  /** 有任何一項不合規則時是 null。 */
  request: ReviewFromBacktest | null;
  errors: FieldErrors<Field>;
}

export function readReviewForm(values: ReviewFormValues, limits: Limits): ReviewFormResult {
  const maxSetups = parseCountInput(values.maxSetups, 1, limits.max_setups);
  const maxTokens = parseCountInput(values.maxTokens, 1, limits.max_total_tokens);
  const errors = compactErrors<Field>({
    backtestId: values.backtestId === "" ? "請選一個已經完成的回測。" : undefined,
    name: validateJobName(values.name),
    maxSetups: maxSetups.error,
    maxTokens: maxTokens.error,
  });
  if (Object.keys(errors).length > 0 || maxSetups.value === null || maxTokens.value === null) {
    return { request: null, errors };
  }
  return {
    request: {
      backtestId: values.backtestId,
      name: values.name.trim(),
      pipeline: values.pipeline,
      disabled_sources: values.disabledSources,
      max_setups: maxSetups.value,
      max_total_tokens: maxTokens.value,
    },
    errors,
  };
}
