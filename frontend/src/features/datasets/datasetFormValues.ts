import { formatCount } from "@/lib/format";
import { compactErrors, parseUtcInput, type FieldErrors } from "@/lib/formInput";
import { listExchanges, symbolKey } from "@/lib/marketSymbols";
import type { DatasetBuildRequest, DatasetRecipeRequest, SetupDefinition } from "@/types/dataset";
import type { MarketSymbol } from "@/types/market";

/** 後端的上限（backend/app/modules/datasets/recipe.py 與 backend/app/schemas/dataset.py）。 */
export const MAX_SYMBOLS_PER_DATASET = 10;
export const MAX_DEFINITIONS_PER_DATASET = 12;
export const MAX_DESCRIPTION_LENGTH = 2000;
const MAX_NAME_LENGTH = 64;

/** 與後端的 `DATASET_NAME_PATTERN` 相同。 */
const DATASET_NAME_PATTERN = /^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$/;

/** 進階設定的四個欄位。 */
export type AdvancedField = "warmupDays" | "maxHoldingBars" | "embargoHours" | "walkForwardFolds";

/** 表單目前的內容。數值欄位保留使用者輸入的文字，留白表示使用後端的預設值。 */
export interface DatasetFormValues extends Record<AdvancedField, string> {
  name: string;
  description: string;
  /** 勾選的標的（`symbolKey`）。 */
  symbolKeys: readonly string[];
  /** `<input type="datetime-local">` 的值，一律視為 UTC。 */
  start: string;
  end: string;
  /** 勾選的 Setup 定義（名稱）。 */
  definitions: readonly string[];
}

export type DatasetFormField =
  | "name"
  | "description"
  | "symbols"
  | "start"
  | "end"
  | "definitions"
  | AdvancedField;

export type DatasetFormErrors = FieldErrors<DatasetFormField>;

/** 名稱、標的、範圍與定義都由使用者自己決定，不預先填入；進階設定預設留白。 */
export const INITIAL_DATASET_FORM_VALUES: DatasetFormValues = {
  name: "",
  description: "",
  symbolKeys: [],
  start: "",
  end: "",
  definitions: [],
  warmupDays: "",
  maxHoldingBars: "",
  embargoHours: "",
  walkForwardFolds: "",
};

/** 一個進階設定欄位：對應配方裡的哪個參數、後端的預設值與允許的範圍。 */
export interface AdvancedFieldSpec {
  field: AdvancedField;
  label: string;
  /** 這個參數的作用。 */
  description: string;
  /** 留白時後端使用的值，只用來寫在說明裡，不會被送出。 */
  defaultValue: number;
  min: number;
  max: number;
  isInteger: boolean;
}

/** 預設值與範圍以後端為準（recipe.py 的 DatasetRecipe / SplitSettings、builder.py 的 LabelSettings）。 */
export const ADVANCED_FIELDS: readonly AdvancedFieldSpec[] = [
  {
    field: "warmupDays",
    label: "暖機天數 warmup_days",
    description: "開始時間之前多讀幾天的 K 線，讓結構、區域與流動性在開始時已經就緒。",
    defaultValue: 90,
    min: 0,
    max: 730,
    isInteger: true,
  },
  {
    field: "maxHoldingBars",
    label: "最長持有 K 線數 label.max_holding_bars",
    description: "成交之後最多持有幾根 K 線（Setup 所在的時間框架）。",
    defaultValue: 96,
    min: 1,
    max: 10_000,
    isInteger: true,
  },
  {
    field: "embargoHours",
    label: "切分間隔（小時）split.embargo_hours",
    description: "訓練、驗證、測試相鄰兩段之間至少隔開多久，避免標籤跨到下一段。",
    defaultValue: 24,
    min: 0,
    max: 720,
    isInteger: false,
  },
  {
    field: "walkForwardFolds",
    label: "Walk-forward 折數 split.walk_forward_folds",
    description: "0 代表不做 Walk-forward。",
    defaultValue: 0,
    min: 0,
    max: 20,
    isInteger: true,
  },
];

function selectSymbols(
  values: DatasetFormValues,
  symbols: readonly MarketSymbol[],
): MarketSymbol[] {
  return symbols.filter((symbol) => values.symbolKeys.includes(symbolKey(symbol)));
}

function validateName(name: string): string | undefined {
  const trimmed = name.trim();
  if (trimmed === "") {
    return "請輸入資料集名稱。";
  }
  return DATASET_NAME_PATTERN.test(trimmed)
    ? undefined
    : `名稱只能使用英文字母、數字、底線、句點與連字號，以英文字母或數字開頭，最多 ${MAX_NAME_LENGTH} 個字元。`;
}

function validateSymbols(selected: readonly MarketSymbol[]): string | undefined {
  if (selected.length === 0) {
    return "請至少選擇一個標的。";
  }
  if (selected.length > MAX_SYMBOLS_PER_DATASET) {
    return `一個資料集最多 ${MAX_SYMBOLS_PER_DATASET} 個標的。`;
  }
  return listExchanges(selected).length > 1 ? "一個資料集只能包含同一個交易所的標的。" : undefined;
}

function validateDefinitions(definitions: readonly string[]): string | undefined {
  if (definitions.length === 0) {
    return "請至少選擇一份 Setup 定義。";
  }
  return definitions.length > MAX_DEFINITIONS_PER_DATASET
    ? `一個資料集最多 ${MAX_DEFINITIONS_PER_DATASET} 份 Setup 定義。`
    : undefined;
}

/** 起訖時間都必填，而且結束要晚於開始。兩個都沒填時一次指出來。 */
function validateRange(values: DatasetFormValues): DatasetFormErrors {
  const start = parseUtcInput(values.start);
  const end = parseUtcInput(values.end);
  if (start === null || end === null) {
    return compactErrors<DatasetFormField>({
      start: start === null ? "請輸入開始時間。" : undefined,
      end: end === null ? "請輸入結束時間。" : undefined,
    });
  }
  return Date.parse(end) > Date.parse(start) ? {} : { end: "結束時間必須晚於開始時間。" };
}

/** 進階設定欄位的值：留白是 null（使用後端的預設值），不合規則是 undefined。 */
function parseAdvanced(text: string, spec: AdvancedFieldSpec): number | null | undefined {
  if (text.trim() === "") {
    return null;
  }
  const value = Number(text);
  const isNumber = spec.isInteger ? Number.isInteger(value) : Number.isFinite(value);
  return isNumber && value >= spec.min && value <= spec.max ? value : undefined;
}

function validateAdvanced(values: DatasetFormValues): DatasetFormErrors {
  const entries = ADVANCED_FIELDS.map((spec) => {
    const kind = spec.isInteger ? "整數" : "數值";
    const message = `請輸入 ${formatCount(spec.min)} 到 ${formatCount(spec.max)} 之間的${kind}，或留白使用預設值。`;
    return [spec.field, parseAdvanced(values[spec.field], spec) === undefined ? message : undefined];
  });
  return compactErrors<DatasetFormField>(Object.fromEntries(entries));
}

/** 送出之前的檢查，規則與後端的配方一致，讓使用者不必等後端回 422 才知道哪裡漏填。 */
export function validateDatasetForm(
  values: DatasetFormValues,
  symbols: readonly MarketSymbol[],
): DatasetFormErrors {
  const isDescriptionTooLong = values.description.trim().length > MAX_DESCRIPTION_LENGTH;

  return compactErrors<DatasetFormField>({
    name: validateName(values.name),
    description: isDescriptionTooLong
      ? `說明最多 ${formatCount(MAX_DESCRIPTION_LENGTH)} 個字元。`
      : undefined,
    symbols: validateSymbols(selectSymbols(values, symbols)),
    ...validateRange(values),
    definitions: validateDefinitions(values.definitions),
    ...validateAdvanced(values),
  });
}

/** 有填的進階設定，轉成數字；留白（或不合規則）的不會出現。 */
function readAdvanced(values: DatasetFormValues): Partial<Record<AdvancedField, number>> {
  const entries = ADVANCED_FIELDS.map((spec) => [spec.field, parseAdvanced(values[spec.field], spec)])
    .filter(([, value]) => typeof value === "number");
  return Object.fromEntries(entries);
}

/** 進階設定在配方裡的位置：`warmup_days` 在最外層，其餘分別在 `label` 與 `split` 底下。 */
function buildAdvancedRecipe(
  values: DatasetFormValues,
): Pick<DatasetRecipeRequest, "warmup_days" | "label" | "split"> {
  const { warmupDays, maxHoldingBars, embargoHours, walkForwardFolds } = readAdvanced(values);
  const split = {
    ...(embargoHours === undefined ? {} : { embargo_hours: embargoHours }),
    ...(walkForwardFolds === undefined ? {} : { walk_forward_folds: walkForwardFolds }),
  };

  return {
    ...(warmupDays === undefined ? {} : { warmup_days: warmupDays }),
    ...(maxHoldingBars === undefined ? {} : { label: { max_holding_bars: maxHoldingBars } }),
    ...(Object.keys(split).length === 0 ? {} : { split }),
  };
}

/**
 * 把表單內容轉成 `POST /api/v1/datasets/build` 的 body。
 * 標的與定義依後端清單的順序排列，與勾選的先後無關；
 * 沒有填的欄位（說明、進階設定）不會出現在請求裡，由後端使用預設值。
 *
 * @throws 沒有完整的時間範圍時（送出之前應該先通過 `validateDatasetForm`）
 */
export function buildDatasetRequest(
  values: DatasetFormValues,
  symbols: readonly MarketSymbol[],
  definitions: readonly SetupDefinition[],
): DatasetBuildRequest {
  const start = parseUtcInput(values.start);
  const end = parseUtcInput(values.end);
  if (start === null || end === null) {
    throw new Error("沒有完整的時間範圍，無法建立資料集請求。");
  }
  const selected = selectSymbols(values, symbols);
  const description = values.description.trim();

  return {
    name: values.name.trim(),
    ...(description === "" ? {} : { description }),
    recipe: {
      exchange: selected[0]?.exchange,
      symbols: selected.map((symbol) => symbol.symbol),
      start,
      end,
      definitions: definitions
        .map((definition) => definition.name)
        .filter((name) => values.definitions.includes(name)),
      ...buildAdvancedRecipe(values),
    },
  };
}
