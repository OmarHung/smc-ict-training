import { describeModel } from "@/features/training/training";
import { describeTask } from "@/features/training/trainingLabels";
import { compactErrors, parseDecimalInput, type FieldErrors } from "@/lib/formInput";
import type { Model, TrainingTask } from "@/types/training";

/**
 * 建立回測表單裡的 AI 過濾：每一列是一個模型加上一個門檻。
 * 分類模型的門檻是校準後的停利機率下限（0 到 1），迴歸模型的門檻是預測淨 R 的下限
 * （backend/app/services/backtest_model_rules.py 與 backtesting/config.py 的 AiFilter）。
 */

/** 表單上的一列。門檻保留使用者輸入的文字。 */
export interface AiFilterValues {
  /** 這一列在表單裡的識別碼（只在畫面上使用，不會送出）。 */
  key: string;
  /** 選的模型（id）；還沒有選的時候是空字串。 */
  modelId: string;
  threshold: string;
}

/** 一列在錯誤清單裡的欄位名稱。 */
export type AiFilterField = `aiFilter.${string}.model` | `aiFilter.${string}.threshold`;

export type AiFilterErrors = FieldErrors<"aiFilters" | AiFilterField>;

export function aiFilterModelField(key: string): AiFilterField {
  return `aiFilter.${key}.model`;
}

export function aiFilterThresholdField(key: string): AiFilterField {
  return `aiFilter.${key}.threshold`;
}

interface ThresholdRange {
  min: number;
  max: number;
}

/** 機率的範圍。 */
const PROBABILITY_RANGE: ThresholdRange = { min: 0, max: 1 };
/** config.py 的 `MAX_R_MULTIPLE`：門檻以 R 為單位時的範圍。 */
const NET_R_RANGE: ThresholdRange = { min: -100, max: 100 };

const CLASSIFICATION: TrainingTask = "classification";

/** 下一列的識別碼：比現有的都大，移除中間的列之後也不會重複。 */
function nextKey(filters: readonly AiFilterValues[]): string {
  const largest = filters.reduce((max, filter) => Math.max(max, Number(filter.key)), 0);
  return String(largest + 1);
}

/** 新增一列空白的過濾；回傳新的陣列。 */
export function addAiFilter(filters: readonly AiFilterValues[]): AiFilterValues[] {
  return [...filters, { key: nextKey(filters), modelId: "", threshold: "" }];
}

/** 移除一列；回傳新的陣列。 */
export function removeAiFilter(filters: readonly AiFilterValues[], key: string): AiFilterValues[] {
  return filters.filter((filter) => filter.key !== key);
}

/** 修改一列的模型或門檻；回傳新的陣列。 */
export function updateAiFilter(
  filters: readonly AiFilterValues[],
  key: string,
  patch: Partial<Pick<AiFilterValues, "modelId" | "threshold">>,
): AiFilterValues[] {
  return filters.map((filter) => (filter.key === key ? { ...filter, ...patch } : filter));
}

/** 這一列選的模型；還沒有選、或它已經不在清單裡時是 null。 */
export function findModel(models: readonly Model[], modelId: string): Model | null {
  return models.find((model) => model.id === modelId) ?? null;
}

/** 模型在選單裡的名稱：名稱、版本與種類；沒有通過啟用門檻的直接標出來。 */
export function describeModelOption(model: Model): string {
  const gate = model.gates_passed ? "" : " · 未通過啟用門檻";
  return `${describeModel(model)} · ${describeTask(model.task)}${gate}`;
}

function thresholdRange(model: Model | null): ThresholdRange {
  return model?.task === CLASSIFICATION ? PROBABILITY_RANGE : NET_R_RANGE;
}

/** 門檻欄位下方的說明：這個數字對選的那一種模型代表什麼。 */
export function describeThreshold(model: Model | null): string {
  if (model === null) {
    return "先選模型：分類模型的門檻是校準後的停利機率下限（0 到 1），迴歸模型的門檻是預測淨 R 的下限。";
  }
  const { min, max } = thresholdRange(model);
  const meaning =
    model.task === CLASSIFICATION ? "校準後的停利機率下限" : "預測淨 R 的下限";
  return `${meaning}（${min} 到 ${max}）：分數低於這個值、或算不出分數的 Setup 不交易。`;
}

/** 門檻的數值；留白、不是數值或超出那一種模型的範圍時是 undefined。 */
export function parseThreshold(text: string, model: Model | null): number | undefined {
  if (text.trim() === "") {
    return undefined;
  }
  const value = parseDecimalInput(text);
  const { min, max } = thresholdRange(model);
  return value !== null && value >= min && value <= max ? value : undefined;
}

function validateModel(model: Model | null, isDuplicate: boolean): string | undefined {
  if (model === null) {
    return "請選擇模型，或移除這一列。";
  }
  return isDuplicate ? "這個模型已經在另一列選過了：同一個模型只能用一次。" : undefined;
}

function validateThreshold(text: string, model: Model | null): string | undefined {
  if (text.trim() === "") {
    return "請輸入門檻。";
  }
  if (parseThreshold(text, model) !== undefined) {
    return undefined;
  }
  const { min, max } = thresholdRange(model);
  const range = `請輸入 ${min} 到 ${max} 之間的數值。`;
  if (model === null) {
    return range;
  }
  return model.task === CLASSIFICATION
    ? `分類模型的門檻是校準後的停利機率下限，${range}`
    : `迴歸模型的門檻是預測淨 R 的下限，${range}`;
}

/**
 * 每一列都要選模型、填門檻；同一個模型不能出現兩次，列數不能超過後端的上限。
 *
 * @param models 可以選的模型；清單還沒有取得時是空的，已經選的列會被要求重新選
 * @param maxFilters `GET /backtests/options` 的 `limits.max_ai_filters`
 */
export function validateAiFilters(
  filters: readonly AiFilterValues[],
  models: readonly Model[],
  maxFilters: number,
): AiFilterErrors {
  const entries = filters.flatMap((filter, index) => {
    const model = findModel(models, filter.modelId);
    const firstIndex = filters.findIndex((other) => other.modelId === filter.modelId);
    return [
      [aiFilterModelField(filter.key), validateModel(model, firstIndex < index)],
      [aiFilterThresholdField(filter.key), validateThreshold(filter.threshold, model)],
    ];
  });

  return compactErrors<"aiFilters" | AiFilterField>({
    aiFilters: filters.length > maxFilters ? `AI 過濾最多 ${maxFilters} 個。` : undefined,
    ...Object.fromEntries(entries),
  });
}
