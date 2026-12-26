import {
  compactErrors,
  parseDecimalInput,
  validateJobName,
  type FieldErrors,
} from "@/lib/formInput";
import type {
  Condition,
  ExperimentRequest,
  ResearchCatalog,
  ResearchFeature,
} from "@/types/research";

/** 後端的下限（ExperimentRequest.hypothesis）。 */
const MIN_HYPOTHESIS_LENGTH = 10;

export interface ConditionValues {
  id: number;
  feature: string;
  op: string;
  value: string;
}

export interface VariantValues {
  id: number;
  conditions: readonly ConditionValues[];
}

export interface ResearchFormValues {
  name: string;
  hypothesis: string;
  pattern: string;
  timeframe: string;
  variants: readonly VariantValues[];
}

export const INITIAL_RESEARCH_VALUES: ResearchFormValues = {
  name: "",
  hypothesis: "",
  pattern: "",
  timeframe: "",
  variants: [{ id: 0, conditions: [{ id: 1, feature: "", op: "", value: "" }] }],
};

type Field = "name" | "hypothesis" | "pattern" | "timeframe" | "variants";

export interface ResearchFormResult {
  request: ExperimentRequest | null;
  errors: FieldErrors<Field>;
  /** 每個條件自己的錯誤，以條件的 id 為鍵。 */
  conditionErrors: Readonly<Record<number, string>>;
}

type Parsed = { condition: Condition } | { error: string };

function parseNumber(values: ConditionValues, feature: ResearchFeature): Parsed {
  const value = parseDecimalInput(values.value);
  const { low, high } = feature;
  if (values.op !== "gte" && values.op !== "lte") {
    return { error: "請選擇至少或至多。" };
  }
  if (value === null || low === null || high === null || value < low || value > high) {
    return { error: `請填 ${low} 到 ${high} 的數字。` };
  }
  return { condition: { feature: feature.key, op: values.op, value } };
}

export function parseCondition(values: ConditionValues, catalog: ResearchCatalog): Parsed {
  const feature = catalog.features.find(({ key }) => key === values.feature);
  if (feature === undefined) {
    return { error: "請選擇特徵。" };
  }
  if (feature.kind === "number") {
    return parseNumber(values, feature);
  }
  if (values.value === "") {
    return { error: "請選擇內容。" };
  }
  const value = feature.kind === "flag" ? values.value === "true" : values.value;
  return { condition: { feature: feature.key, op: "eq", value } };
}

function variantKey(conditions: readonly Condition[]): string {
  return conditions
    .map(({ feature, op, value }) => `${feature}|${op}|${value}`)
    .sort()
    .join("&");
}

function hasRepeats(items: readonly string[]): boolean {
  return new Set(items).size < items.length;
}

function validateVariants(variants: readonly Condition[][]): string | undefined {
  if (variants.some((items) => hasRepeats(items.map(({ feature, op }) => `${feature}|${op}`)))) {
    return "同一組裡，同一個特徵的同一種比較只能出現一次。";
  }
  return hasRepeats(variants.map(variantKey)) ? "有兩組條件的內容相同。" : undefined;
}

export function readResearchForm(
  values: ResearchFormValues,
  catalog: ResearchCatalog,
): ResearchFormResult {
  const parsed = values.variants.map(({ conditions }) =>
    conditions.map((item) => ({ id: item.id, result: parseCondition(item, catalog) })),
  );
  const conditionErrors = Object.fromEntries(
    parsed.flat().flatMap(({ id, result }) => ("error" in result ? [[id, result.error]] : [])),
  );
  const variants = parsed.map((items) =>
    items.flatMap(({ result }) => ("condition" in result ? [result.condition] : [])),
  );
  const isIncomplete = Object.keys(conditionErrors).length > 0;
  const hypothesis = values.hypothesis.trim();
  const errors = compactErrors<Field>({
    name: validateJobName(values.name),
    hypothesis:
      hypothesis.length < MIN_HYPOTHESIS_LENGTH
        ? `請至少寫 ${MIN_HYPOTHESIS_LENGTH} 個字：預期會怎樣、為什麼。`
        : undefined,
    pattern: values.pattern === "" ? "請選擇型態。" : undefined,
    timeframe: values.timeframe === "" ? "請選擇時間框架。" : undefined,
    variants: isIncomplete ? undefined : validateVariants(variants),
  });
  if (isIncomplete || Object.keys(errors).length > 0) {
    return { request: null, errors, conditionErrors };
  }
  const { pattern, timeframe } = values;
  return {
    request: { name: values.name.trim(), hypothesis, pattern, timeframe, variants },
    errors,
    conditionErrors,
  };
}
