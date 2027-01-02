import type { TrainingTask } from "@/types/training";

/**
 * 訓練與模型的代碼對應的名稱。專有名詞保留英文；
 * 沒有對應的代碼（後端之後新增的）直接顯示代碼本身。
 *
 * 模型的輸出是「停利 / 停損 / 逾時的機率」，不是勝率；這裡的名稱都照這個說法。
 */

const TASK_LABELS: Readonly<Record<string, string>> = {
  classification: "分類 Classification",
  regression: "迴歸 Regression",
};

/** 每一種模型預測的是什麼。 */
const TASK_PURPOSES: Readonly<Record<string, string>> = {
  classification: "預測停利 / 停損 / 逾時的機率",
  regression: "預測 Expected R",
};

const ALGORITHM_LABELS: Readonly<Record<string, string>> = {
  logistic_regression: "Logistic Regression",
  random_forest: "Random Forest",
  xgboost: "XGBoost",
  lightgbm: "LightGBM",
};

const CALIBRATION_LABELS: Readonly<Record<string, string>> = {
  none: "不校準 None",
  sigmoid: "Sigmoid（Platt Scaling）",
  isotonic: "Isotonic Regression",
};

const CLASS_WEIGHT_LABELS: Readonly<Record<string, string>> = {
  none: "不調整 None",
  balanced: "平衡 Balanced",
};

/** 訓練工作執行到哪一步（backend 的訓練流程）。 */
const STAGE_LABELS: Readonly<Record<string, string>> = {
  loading: "讀取資料 Loading",
  training: "訓練模型 Training",
  explaining: "計算 SHAP Explaining",
  saving: "儲存模型 Saving",
};

/** 與基準比較時用的損失。 */
const LOSS_METRIC_LABELS: Readonly<Record<string, string>> = {
  log_loss: "Log Loss",
  squared_error: "平方誤差 Squared Error",
};

/** Expected R 模型的四個目標。 */
const TARGET_LABELS: Readonly<Record<string, string>> = {
  realized_r_net: "淨 R realized_r_net",
  mfe_r: "MFE mfe_r",
  mae_r: "MAE mae_r",
  bars_held: "持有 K 線數 bars_held",
};

/** 啟用門檻的檢查項目（backend/app/modules/training/gates.py）。 */
const GATE_LABELS: Readonly<Record<string, string>> = {
  test_samples: "測試集樣本數",
  beats_baseline: "比基準好",
  calibrated: "機率經過校準",
  score_direction: "分數的方向沒有被校準反過來",
  calibration_error: "校準誤差 ECE",
  training_version: "評估方法的版本",
  library_versions: "執行環境的套件版本",
  artifact_checksum: "模型檔的檢查碼",
  new_samples: "兩個模型都沒看過的樣本",
  beats_champion: "預測比原本的模型準",
  selection_not_worse: "挑出來的 Setup 沒有比較差",
};

const CLASS_LABELS: Readonly<Record<string, string>> = {
  tp: "停利 TP",
  sl: "停損 SL",
  timeout: "逾時 Timeout",
};

/** 排序結果用哪個分數挑 Setup。 */
const SELECTION_SCORE_LABELS: Readonly<Record<string, string>> = {
  p_tp: "停利機率 p_tp",
  expected_r: "Expected R",
};

const EXPLANATION_METHOD_LABELS: Readonly<Record<string, string>> = {
  tree_shap: "Tree SHAP",
  linear_shap: "Linear SHAP",
};

/** SHAP 值的單位。 */
const EXPLANATION_UNIT_LABELS: Readonly<Record<string, string>> = {
  probability: "機率",
  raw_score: "原始分數（log-odds）",
  target: "目標本身的單位",
};

/** 「排序能力」那個數字在兩種模型各是什麼。 */
const RANKING_LABELS: Readonly<Record<TrainingTask, string>> = {
  classification: "停利的 ROC AUC",
  regression: "預測與實際淨 R 的等級相關 Spearman",
};

function labelFor(labels: Readonly<Record<string, string>>, code: string): string {
  return labels[code] ?? code;
}

export function describeTask(code: string): string {
  return labelFor(TASK_LABELS, code);
}

export function describeTaskPurpose(code: string): string {
  return labelFor(TASK_PURPOSES, code);
}

export function describeAlgorithm(code: string): string {
  return labelFor(ALGORITHM_LABELS, code);
}

export function describeCalibration(code: string): string {
  return labelFor(CALIBRATION_LABELS, code);
}

export function describeClassWeight(code: string): string {
  return labelFor(CLASS_WEIGHT_LABELS, code);
}

export function describeStage(code: string): string {
  return labelFor(STAGE_LABELS, code);
}

export function describeLossMetric(code: string): string {
  return labelFor(LOSS_METRIC_LABELS, code);
}

export function describeTarget(code: string): string {
  return labelFor(TARGET_LABELS, code);
}

export function describeGate(code: string): string {
  return labelFor(GATE_LABELS, code);
}

export function describeClass(code: string): string {
  return labelFor(CLASS_LABELS, code);
}

export function describeSelectionScore(code: string): string {
  return labelFor(SELECTION_SCORE_LABELS, code);
}

export function describeExplanationMethod(code: string): string {
  return labelFor(EXPLANATION_METHOD_LABELS, code);
}

export function describeExplanationUnit(code: string): string {
  return labelFor(EXPLANATION_UNIT_LABELS, code);
}

export function describeRanking(task: TrainingTask): string {
  return RANKING_LABELS[task];
}
