import { formatDecimal } from "@/lib/format";
import { compactErrors, type FieldErrors } from "@/lib/formInput";
import type {
  AlgorithmOption,
  ParamOption,
  TrainingJobRequest,
  TrainingOptions,
  TrainingSpecRequest,
  TrainingTask,
} from "@/types/training";

/** 後端的上限（backend/app/modules/training/spec.py）。 */
export const MAX_SEED = 2_147_483_647;
const MIN_SEED = 0;
const MAX_NAME_LENGTH = 64;

/** 與後端的模型名稱規則相同。 */
const MODEL_NAME_PATTERN = /^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$/;

/** 後端用來表示「整數」的超參數種類。 */
const INTEGER_KIND = "integer";

const CLASSIFICATION: TrainingTask = "classification";

/** 表單目前的內容。數值欄位保留使用者輸入的文字，留白表示使用後端的預設值。 */
export interface TrainingFormValues {
  /** 模型名稱。 */
  name: string;
  /** 選的資料集版本（id）。 */
  datasetVersionId: string;
  /** 模型的種類；還沒有選的時候是空字串。 */
  task: TrainingTask | "";
  algorithm: string;
  /** 超參數名稱 → 使用者輸入的文字。 */
  params: Readonly<Record<string, string>>;
  /** 校準方法（只有分類模型）；空字串表示使用後端的預設值。 */
  calibration: string;
  /** 類別權重（只有分類模型）；空字串表示使用後端的預設值。 */
  classWeight: string;
  useSampleWeight: boolean;
  seed: string;
}

/** 超參數在錯誤清單裡的欄位名稱。 */
export type ParamField = `param.${string}`;

export function paramField(name: string): ParamField {
  return `param.${name}`;
}

export type TrainingFormField = "name" | "dataset" | "task" | "algorithm" | "seed" | ParamField;

export type TrainingFormErrors = FieldErrors<TrainingFormField>;

/**
 * 名稱、資料集、模型的種類與演算法都由使用者自己決定，不預先填入；
 * 超參數、校準、類別權重與 seed 留白，由後端使用預設值。樣本權重與後端的預設相同（使用）。
 */
export const INITIAL_TRAINING_FORM_VALUES: TrainingFormValues = {
  name: "",
  datasetVersionId: "",
  task: "",
  algorithm: "",
  params: {},
  calibration: "",
  classWeight: "",
  useSampleWeight: true,
  seed: "",
};

/** 這一種模型可以用的演算法，包含沒有安裝的（畫面上不能選，但要說明原因）。 */
export function listAlgorithms(
  options: TrainingOptions,
  task: TrainingTask | "",
): AlgorithmOption[] {
  return task === "" ? [] : options.algorithms.filter((algorithm) => algorithm.tasks.includes(task));
}

/** 表單選的演算法；還沒有選、或它不支援選的那一種模型時是 null。 */
export function findAlgorithm(
  options: TrainingOptions,
  values: Pick<TrainingFormValues, "task" | "algorithm">,
): AlgorithmOption | null {
  const algorithms = listAlgorithms(options, values.task);
  return algorithms.find((algorithm) => algorithm.name === values.algorithm) ?? null;
}

/** 換一種模型：演算法、超參數、校準與類別權重都跟模型的種類有關，全部清掉重選。 */
export function selectTask(values: TrainingFormValues, task: TrainingTask): TrainingFormValues {
  if (values.task === task) {
    return values;
  }
  return { ...values, task, algorithm: "", params: {}, calibration: "", classWeight: "" };
}

/** 換演算法：每個演算法的超參數不同，先前填的不帶過去。 */
export function selectAlgorithm(values: TrainingFormValues, algorithm: string): TrainingFormValues {
  return { ...values, algorithm, params: {} };
}

function describeKind(param: ParamOption): string {
  return param.kind === INTEGER_KIND ? "整數" : "數值";
}

function describeRange(minimum: number, maximum: number): string {
  return `${formatDecimal(minimum)} 到 ${formatDecimal(maximum)}`;
}

/** 超參數欄位下方的說明：後端的預設值與允許的範圍。 */
export function describeParamRange(param: ParamOption): string {
  const range = describeRange(param.minimum, param.maximum);
  return `留白使用後端的預設值 ${formatDecimal(param.default)}（可填 ${range} 的${describeKind(param)}）。`;
}

/** 數值欄位的值：留白是 null（使用後端的預設值），不合規則是 undefined。 */
function parseNumber(
  text: string,
  isInteger: boolean,
  minimum: number,
  maximum: number,
): number | null | undefined {
  if (text.trim() === "") {
    return null;
  }
  const value = Number(text);
  const isNumber = isInteger ? Number.isInteger(value) : Number.isFinite(value);
  return isNumber && value >= minimum && value <= maximum ? value : undefined;
}

function parseParam(values: TrainingFormValues, param: ParamOption): number | null | undefined {
  const text = values.params[param.name] ?? "";
  return parseNumber(text, param.kind === INTEGER_KIND, param.minimum, param.maximum);
}

function parseSeed(seed: string): number | null | undefined {
  return parseNumber(seed, true, MIN_SEED, MAX_SEED);
}

function validateName(name: string): string | undefined {
  const trimmed = name.trim();
  if (trimmed === "") {
    return "請輸入模型名稱。";
  }
  return MODEL_NAME_PATTERN.test(trimmed)
    ? undefined
    : `名稱只能使用英文字母、數字、底線、句點與連字號，以英文字母或數字開頭，最多 ${MAX_NAME_LENGTH} 個字元。`;
}

function validateAlgorithm(algorithm: AlgorithmOption | null): string | undefined {
  if (algorithm === null) {
    return "請選擇演算法。";
  }
  if (algorithm.is_available) {
    return undefined;
  }
  const reason = algorithm.unavailable_reason ?? "後端沒有說明原因";
  return `這個演算法目前不能使用：${reason}`;
}

function rangeMessage(minimum: number, maximum: number, kind: string): string {
  return `請輸入 ${describeRange(minimum, maximum)} 之間的${kind}，或留白使用預設值。`;
}

function validateParams(
  values: TrainingFormValues,
  algorithm: AlgorithmOption | null,
): TrainingFormErrors {
  const entries = (algorithm?.params ?? []).map((param) => {
    const message = rangeMessage(param.minimum, param.maximum, describeKind(param));
    return [paramField(param.name), parseParam(values, param) === undefined ? message : undefined];
  });
  return compactErrors<TrainingFormField>(Object.fromEntries(entries));
}

/** 送出之前的檢查，規則與後端一致，讓使用者不必等後端回 422 才知道哪裡填錯。 */
export function validateTrainingForm(
  values: TrainingFormValues,
  options: TrainingOptions,
): TrainingFormErrors {
  const algorithm = findAlgorithm(options, values);
  const isSeedInvalid = parseSeed(values.seed) === undefined;

  return compactErrors<TrainingFormField>({
    name: validateName(values.name),
    dataset: values.datasetVersionId === "" ? "請選擇資料集版本。" : undefined,
    task: values.task === "" ? "請選擇模型的種類。" : undefined,
    algorithm: validateAlgorithm(algorithm),
    ...validateParams(values, algorithm),
    seed: isSeedInvalid ? rangeMessage(MIN_SEED, MAX_SEED, "整數") : undefined,
  });
}

/** 有填的超參數，轉成數字；留白（或不合規則、不屬於這個演算法）的不會出現。 */
function readParams(
  values: TrainingFormValues,
  algorithm: AlgorithmOption | null,
): Record<string, number> {
  const entries = (algorithm?.params ?? [])
    .map((param) => [param.name, parseParam(values, param)] as const)
    .filter((entry): entry is readonly [string, number] => typeof entry[1] === "number");
  return Object.fromEntries(entries);
}

/** 只有分類模型才有校準與類別權重；迴歸模型一律不送，由後端使用 none。 */
function buildClassificationSettings(
  values: TrainingFormValues,
): Pick<TrainingSpecRequest, "calibration" | "class_weight"> {
  if (values.task !== CLASSIFICATION) {
    return {};
  }
  return {
    ...(values.calibration === "" ? {} : { calibration: values.calibration }),
    ...(values.classWeight === "" ? {} : { class_weight: values.classWeight }),
  };
}

/**
 * 把表單內容轉成 `POST /api/v1/training/jobs` 的 body。
 * 沒有填的欄位（超參數、校準、類別權重、seed）不會出現在請求裡，由後端使用預設值。
 *
 * @throws 沒有選模型的種類時（送出之前應該先通過 `validateTrainingForm`）
 */
export function buildTrainingRequest(
  values: TrainingFormValues,
  options: TrainingOptions,
): TrainingJobRequest {
  if (values.task === "") {
    throw new Error("沒有選擇模型的種類，無法建立訓練請求。");
  }
  const params = readParams(values, findAlgorithm(options, values));
  const seed = parseSeed(values.seed);

  return {
    name: values.name.trim(),
    dataset_version_id: values.datasetVersionId,
    spec: {
      task: values.task,
      algorithm: values.algorithm,
      ...(Object.keys(params).length === 0 ? {} : { params }),
      ...buildClassificationSettings(values),
      use_sample_weight: values.useSampleWeight,
      ...(typeof seed === "number" ? { seed } : {}),
    },
  };
}
