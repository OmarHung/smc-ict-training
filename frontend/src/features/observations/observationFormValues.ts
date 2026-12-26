import { compactErrors, parseCountInput, validateJobName, type FieldErrors } from "@/lib/formInput";
import type { AgentOptions, EvidenceSource, ObservationRequest, Pipeline } from "@/types/agents";

/** 與後端 `ObservationRequest` 的預設值相同。 */
const DEFAULT_MAX_SETUPS = 100;
const DEFAULT_MAX_TOKENS = 3_000_000;

export interface ObservationFormValues {
  accountId: string;
  name: string;
  pipeline: Pipeline;
  disabledSources: EvidenceSource[];
  maxSetups: string;
  maxTokens: string;
}

export const INITIAL_OBSERVATION_VALUES: ObservationFormValues = {
  accountId: "",
  name: "",
  pipeline: "single_agent",
  disabledSources: [],
  maxSetups: String(DEFAULT_MAX_SETUPS),
  maxTokens: String(DEFAULT_MAX_TOKENS),
};

type Field = "accountId" | "name" | "maxSetups" | "maxTokens";
type Limits = Pick<AgentOptions, "max_setups" | "max_total_tokens">;

export type ObservationFormResult =
  | { request: ObservationRequest; errors: FieldErrors<Field> }
  | { request: null; errors: FieldErrors<Field> };

/** 檢查欄位並組成請求；有任何一項不合規則時沒有請求。 */
export function readObservationForm(
  values: ObservationFormValues,
  limits: Limits,
): ObservationFormResult {
  const maxSetups = parseCountInput(values.maxSetups, 1, limits.max_setups);
  const maxTokens = parseCountInput(values.maxTokens, 1, limits.max_total_tokens);
  const errors = compactErrors<Field>({
    accountId: values.accountId === "" ? "請選一個進行中的模擬交易。" : undefined,
    name: validateJobName(values.name),
    maxSetups: maxSetups.error,
    maxTokens: maxTokens.error,
  });
  if (Object.keys(errors).length > 0 || maxSetups.value === null || maxTokens.value === null) {
    return { request: null, errors };
  }
  return {
    request: {
      account_id: values.accountId,
      name: values.name.trim(),
      pipeline: values.pipeline,
      disabled_sources: values.disabledSources,
      max_setups: maxSetups.value,
      max_total_tokens: maxTokens.value,
    },
    errors,
  };
}
