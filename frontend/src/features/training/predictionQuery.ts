import type {
  CalibrationInfo,
  CalibrationRule,
  PredictionQuery,
  PredictionSplit,
} from "@/types/training";

import { describeCalibration } from "./trainingLabels";

/** 預測表格一頁的筆數（後端的上限是 1000）。 */
export const PREDICTION_PAGE_SIZE = 25;

/** 預設看測試集：只有這一段是模型與校準器都沒看過的資料，貢獻也只有這一段才有。 */
export const DEFAULT_PREDICTION_SPLIT: PredictionSplit = "test";

/** 後端表示「沒有做校準」的校準方法。 */
const NO_CALIBRATION = "none";

/** 一頁預測的查詢條件。 */
export function buildPredictionQuery(split: PredictionSplit, offset: number): PredictionQuery {
  return { split, limit: PREDICTION_PAGE_SIZE, offset };
}

/** 評估報告裡「停利」這個類別的名稱。 */
const TP_CLASS = "tp";

/** 後端表示「這個類別沒有被校準」的函式種類（驗證集裡只有單一結果時）。 */
const IDENTITY_KIND = "identity";

const SIGMOID_KIND = "sigmoid";

/**
 * 停利機率與模型原始輸出之間的關係：
 * - `raw`：沒有校準，機率就是模型直接輸出的
 * - `calibrated`：經過校準，而且校準沒有改變排序
 * - `inverted`：經過校準，而且校準把排序反了過來（Sigmoid 的斜率是負的）
 * - `unknown`：模型的設定沒有記錄校準方法
 */
export type TpCalibration = "raw" | "calibrated" | "inverted" | "unknown";

/** 模型輸出的機率是哪一種：欄位名稱後面的註記，以及表格上方的說明。 */
export interface ProbabilityKind {
  /** 停損與逾時機率的註記。 */
  suffix: string;
  /** 停利機率的註記；停利類別沒有被校準時與其他兩個不同。 */
  tpSuffix: string;
  note: string;
  tpCalibration: TpCalibration;
}

/** 停利類別實際套用的校準函式；評估報告還沒回來、或沒有記錄時是 null。 */
export function readTpRule(calibration: CalibrationInfo | null | undefined): CalibrationRule | null {
  return calibration?.parameters?.[TP_CLASS] ?? null;
}

/**
 * 預測裡的機率是校準後的還是未校準的。
 *
 * @param calibration 模型的設定裡記錄的校準方法；沒有記錄時是 null
 * @param tpRule 停利類別實際套用的校準函式（評估報告）；不知道時是 null，只依校準方法判斷
 */
export function describeProbabilityKind(
  calibration: string | null,
  tpRule: CalibrationRule | null = null,
): ProbabilityKind {
  if (calibration === null) {
    return {
      suffix: "",
      tpSuffix: "",
      note: "模型的設定沒有記錄校準方法，無法確定這些機率是否經過校準。",
      tpCalibration: "unknown",
    };
  }
  if (calibration === NO_CALIBRATION) {
    return {
      suffix: "（未校準）",
      tpSuffix: "（未校準）",
      note: "這個模型沒有做校準：機率是模型直接輸出的，沒有經過校準。",
      tpCalibration: "raw",
    };
  }
  const calibrated = `機率是校準後的（${describeCalibration(calibration)}）。`;
  if (tpRule?.kind === IDENTITY_KIND) {
    return {
      suffix: "（校準後）",
      tpSuffix: "（未校準）",
      note: `${calibrated}但停利這個類別沒有被校準（驗證集裡停利只有單一結果，無法配適）：停利機率是模型直接輸出的，不能當成勝率使用。`,
      tpCalibration: "raw",
    };
  }
  const isInverted = tpRule?.kind === SIGMOID_KIND && tpRule.slope !== null && tpRule.slope < 0;
  return {
    suffix: "（校準後）",
    tpSuffix: "（校準後）",
    note: isInverted
      ? `${calibrated}停利類別的校準斜率是負的：校準把模型原本的排序反了過來。`
      : calibrated,
    tpCalibration: isInverted ? "inverted" : "calibrated",
  };
}
