import type { PredictionQuery, PredictionSplit } from "@/types/training";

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

/** 模型輸出的機率是哪一種：欄位名稱後面的註記，以及表格上方的說明。 */
export interface ProbabilityKind {
  suffix: string;
  note: string;
}

/**
 * 預測裡的機率是校準後的還是未校準的。
 *
 * @param calibration 模型的設定裡記錄的校準方法；沒有記錄時是 null
 */
export function describeProbabilityKind(calibration: string | null): ProbabilityKind {
  if (calibration === null) {
    return { suffix: "", note: "模型的設定沒有記錄校準方法，無法確定這些機率是否經過校準。" };
  }
  if (calibration === NO_CALIBRATION) {
    return {
      suffix: "（未校準）",
      note: "這個模型沒有做校準：機率是模型直接輸出的，沒有經過校準。",
    };
  }
  return { suffix: "（校準後）", note: `機率是校準後的（${describeCalibration(calibration)}）。` };
}
