import type {
  ClassificationReport,
  Model,
  ModelDetail,
  Prediction,
  PredictionsMeta,
  RegressionReport,
  TrainingJob,
  TrainingOptions,
} from "@/types/training";

import type { StubResponse } from "./stubBackend";

/**
 * 模型訓練功能的測試專用資料：形狀與數字取自後端 `/api/v1/training/*`、`/api/v1/models/*`
 * 用真實資料訓練出來的回應，只把清單縮短（特徵、校準曲線的格數、演算法）。
 * 只能被 *.test.ts(x) 匯入；畫面上的資料一律來自後端 API。
 *
 * 兩份評估報告是訓練流程 1.0.0 的回應：那一版還沒有 `calibration_noise_tp` 與
 * `train_probabilities`，所以這裡是 null（畫面也要能顯示舊版的報告）。1.1.0 才有的內容
 * 由各個測試自己蓋上去。
 */

export const TRAINING_PATHS = {
  options: "/api/v1/training/options",
  jobs: "/api/v1/training/jobs",
  models: "/api/v1/models",
  /** 「使用中的模型」區塊讀的清單。 */
  activeModels: "/api/v1/models?is_active=true",
} as const;

export function jobRetryPath(jobId: string): string {
  return `${TRAINING_PATHS.jobs}/${jobId}/retry`;
}

export function modelsPath(query: string): string {
  return `${TRAINING_PATHS.models}?${query}`;
}

export function modelPath(modelId: string): string {
  return `${TRAINING_PATHS.models}/${modelId}`;
}

export function metricsPath(modelId: string): string {
  return `${modelPath(modelId)}/metrics`;
}

/** 預測查詢的路徑；`query` 是不含問號的查詢字串，預設是測試集的第一頁。 */
export function predictionsPath(modelId: string, query = "limit=25&offset=0&split=test"): string {
  return `${modelPath(modelId)}/predictions?${query}`;
}

export function activatePath(modelId: string): string {
  return `${modelPath(modelId)}/activate`;
}

export function deactivatePath(modelId: string): string {
  return `${modelPath(modelId)}/deactivate`;
}

export function challengesPath(modelId: string): string {
  return `${modelPath(modelId)}/challenges`;
}

export const TRAINING_OPTIONS: TrainingOptions = {
  training_version: "1.0.0",
  tasks: ["classification", "regression"],
  algorithms: [
    {
      name: "logistic_regression",
      tasks: ["classification"],
      is_available: true,
      unavailable_reason: null,
      params: [
        { name: "alpha", kind: "number", minimum: 0.0001, maximum: 10000, default: 1 },
        { name: "max_iter", kind: "integer", minimum: 50, maximum: 5000, default: 1000 },
      ],
    },
    {
      name: "random_forest",
      tasks: ["classification", "regression"],
      is_available: true,
      unavailable_reason: null,
      params: [
        { name: "n_estimators", kind: "integer", minimum: 10, maximum: 2000, default: 300 },
        { name: "max_features", kind: "number", minimum: 0.05, maximum: 1, default: 0.5 },
      ],
    },
    {
      name: "xgboost",
      tasks: ["classification", "regression"],
      is_available: false,
      unavailable_reason: "這個環境沒有安裝 xgboost",
      params: [{ name: "max_depth", kind: "integer", minimum: 1, maximum: 16, default: 3 }],
    },
  ],
  calibration_methods: ["none", "sigmoid", "isotonic"],
  class_weights: ["none", "balanced"],
  default_calibration: { classification: "sigmoid", regression: "none" },
  default_seed: 42,
  minimum_samples: { train: 50, validation: 20, test: 20 },
  gates: { min_test_samples: 200, max_calibration_error: 0.1 },
};

const DATASET_REF = {
  id: "5d2f1c9a-7b3e-4a51-9c0d-2e8f6a4b1c77",
  name: "btc-eth-2026",
  version: 2,
};

const CLASSIFICATION_SPEC = {
  seed: 42,
  task: "classification",
  params: { n_estimators: 300, max_features: 0.5 },
  algorithm: "random_forest",
  calibration: "sigmoid",
  class_weight: "none",
  training_version: "1.0.0",
  use_sample_weight: true,
};

const REGRESSION_SPEC = { ...CLASSIFICATION_SPEC, task: "regression", calibration: "none" };

export const CLASSIFICATION_MODEL_ID = "def65e65-aed4-4eee-ba7b-9436080b0955";
export const REGRESSION_MODEL_ID = "f70a742c-3edf-4d84-82d9-305a1b0939d4";

/** 訓練完成、已經登錄模型的工作。 */
export const SUCCEEDED_JOB: TrainingJob = {
  id: "c030021d-71df-4337-9762-cf443d035cb1",
  status: "succeeded",
  stage: null,
  name: "setup-outcome-rf",
  task: "classification",
  algorithm: "random_forest",
  dataset: DATASET_REF,
  spec: CLASSIFICATION_SPEC,
  spec_fingerprint: "f7397249a8fd8a17",
  training_version: "1.0.0",
  model_id: CLASSIFICATION_MODEL_ID,
  attempts: 1,
  error_message: null,
  requested_by: "admin",
  created_at: "2026-12-26T00:52:58.489037Z",
  started_at: "2026-12-26T00:52:58.516483Z",
  finished_at: "2026-12-26T00:52:59.010632Z",
};

/** 剛建立、還沒有 worker 接手的工作。 */
export const PENDING_JOB: TrainingJob = {
  ...SUCCEEDED_JOB,
  id: "11111111-aaaa-4aaa-8aaa-111111111111",
  status: "pending",
  name: "expected-r-rf",
  task: "regression",
  spec: REGRESSION_SPEC,
  spec_fingerprint: "45fb4c8257f58a03",
  model_id: null,
  attempts: 0,
  created_at: "2026-12-26T01:10:00Z",
  started_at: null,
  finished_at: null,
};

/** 正在訓練的工作：後端回報目前的階段。 */
export const RUNNING_JOB: TrainingJob = {
  ...PENDING_JOB,
  id: "22222222-bbbb-4bbb-8bbb-222222222222",
  status: "running",
  stage: "training",
  attempts: 1,
  started_at: "2026-12-26T01:10:02Z",
};

/** 讀取資料時失敗的工作：階段停在失敗的那一步，並附上錯誤訊息。 */
export const FAILED_JOB: TrainingJob = {
  ...PENDING_JOB,
  id: "33333333-cccc-4ccc-8ccc-333333333333",
  status: "failed",
  stage: "loading",
  attempts: 1,
  error_message: "訓練集有成交的樣本只有 31 筆（至少要 50 筆）",
  created_at: "2026-12-26T00:40:00Z",
  started_at: "2026-12-26T00:40:01Z",
  finished_at: "2026-12-26T00:40:02Z",
};

/** 失敗的工作重新執行之後：回到等待中，錯誤訊息清掉。 */
export const RETRIED_JOB: TrainingJob = {
  ...FAILED_JOB,
  status: "pending",
  stage: null,
  error_message: null,
  finished_at: null,
};

export const TRAINING_JOBS: TrainingJob[] = [SUCCEEDED_JOB, FAILED_JOB];

/** 沒有比基準好、沒有通過啟用檢查的分類模型（測試集 172 筆，少於門檻的 200 筆）。 */
export const CLASSIFICATION_MODEL: Model = {
  id: CLASSIFICATION_MODEL_ID,
  name: "setup-outcome-rf",
  version: 1,
  task: "classification",
  algorithm: "random_forest",
  dataset: DATASET_REF,
  training_job_id: SUCCEEDED_JOB.id,
  spec_fingerprint: "f7397249a8fd8a17",
  training_version: "1.0.0",
  feature_version: "1.0.0",
  beats_baseline: false,
  summary:
    "測試集的 Log Loss 與基準的差距是 +0.0328（95% 區間 -0.0066 ～ +0.0831），區間包含 0：沒有證據顯示模型比基準好",
  gates_passed: false,
  is_active: false,
  activated_at: null,
  activated_by: null,
  deactivated_at: null,
  headline: {
    samples: 172,
    metric: "log_loss",
    model: 0.7200745263999256,
    baseline: 0.7528763601449983,
    improvement: {
      mean: 0.03280183374507237,
      low: -0.0065846032819715725,
      high: 0.08312109383271117,
    },
    calibration_error: 0.108816805762965,
    ranking: 0.5275537634408602,
  },
  mlflow_run_id: "51230967acda45669a756c4e63c5f333",
  tracking_error: null,
  created_by: "admin",
  created_at: "2026-12-26T00:52:58.974037Z",
};

/** Expected R 模型：同樣沒有比基準好。 */
export const REGRESSION_MODEL: Model = {
  ...CLASSIFICATION_MODEL,
  id: REGRESSION_MODEL_ID,
  name: "expected-r-rf",
  task: "regression",
  training_job_id: "94857f24-fdac-4835-827f-01678dec216e",
  spec_fingerprint: "45fb4c8257f58a03",
  summary:
    "測試集上 realized_r_net 的平方誤差與基準的差距是 +0.3761（95% 區間 -0.0161 ～ +0.8180），區間包含 0：沒有證據顯示模型比基準好",
  headline: {
    samples: 172,
    metric: "squared_error",
    model: 2.0946672767388663,
    baseline: 2.4707193262224574,
    improvement: {
      mean: 0.37605204948359056,
      low: -0.016057819100647505,
      high: 0.8180440746730242,
    },
    calibration_error: null,
    ranking: 0.4522891446926227,
  },
  mlflow_run_id: null,
  tracking_error: "無法連線到追蹤伺服器 http://mlflow:5000",
  created_at: "2026-12-26T00:53:02.804302Z",
};

/** 測試集夠大、明確比基準好、通過啟用檢查，而且正在使用中的分類模型。 */
export const ACTIVE_MODEL: Model = {
  ...CLASSIFICATION_MODEL,
  id: "44444444-dddd-4ddd-8ddd-444444444444",
  name: "setup-outcome-lr",
  version: 3,
  algorithm: "logistic_regression",
  beats_baseline: true,
  summary:
    "測試集的 Log Loss 比基準低 0.0412（95% 區間 +0.0105 ～ +0.0733），區間不包含 0：在這段資料上，模型的機率比基準準確。這不代表它可以獲利",
  gates_passed: true,
  is_active: true,
  activated_at: "2026-12-26T02:00:00Z",
  activated_by: "admin",
  headline: {
    samples: 412,
    metric: "log_loss",
    model: 0.7104,
    baseline: 0.7516,
    improvement: { mean: 0.0412, low: 0.0105, high: 0.0733 },
    calibration_error: 0.0421,
    ranking: 0.5912,
  },
};

export const MODELS: Model[] = [REGRESSION_MODEL, CLASSIFICATION_MODEL];

const FAILED_GATE_CHECKS = [
  {
    name: "test_samples",
    passed: false,
    detail: "測試集有 172 筆有成交的樣本（至少要 200 筆）",
  },
  { name: "beats_baseline", passed: false, detail: CLASSIFICATION_MODEL.summary },
  { name: "calibrated", passed: true, detail: "機率經過 sigmoid 校準" },
  {
    name: "calibration_error",
    passed: false,
    detail: "測試集校準後的 ECE 是 0.1088（上限 0.1）",
  },
];

const LIBRARY_CHECK = {
  name: "library_versions",
  passed: true,
  detail: "執行環境的 Python 與套件版本和訓練時相同",
};

export const NON_CAUSAL_NOTE =
  "SHAP 描述的是模型的輸出依據哪些特徵，不代表這些特徵是價格變動的原因；特徵彼此相關時，貢獻怎麼分配也不是唯一的";

export const TEST_SAMPLE_WARNING =
  "測試集只有 172 筆有成交的樣本（建議至少 200 筆），評估結果的不確定性很大";

export const CALIBRATION_NOTE =
  "校準器是用驗證集配適的，所以驗證集「校準後」的指標偏樂觀；結論請看測試集";

export const TEST_REUSE_NOTE =
  "同一個資料集版本的測試集已經用來評估過 4 個同類的模型。從中挑表現最好的那一個，它在測試集上的數字會偏樂觀；要確認請用新的資料再評估一次";

export const CLASSIFICATION_DETAIL: ModelDetail = {
  ...CLASSIFICATION_MODEL,
  spec: CLASSIFICATION_SPEC,
  feature_names: ["atr_pct", "equal_levels_ahead", "fvg_size_atr"],
  dataset_versions: {
    rule: "1.0.0",
    label: "1.0.0",
    setup: "1.0.0",
    dataset: "1.0.0",
    feature: "1.0.0",
  },
  dataset_checksum: "ab238d4bc26e947c9add59edae83f3900e8942b1650facf66276cdaabca34330",
  library_versions: { python: "3.12.16", "scikit-learn": "1.10.0", shap: "0.54.1" },
  artifact_checksum: "9517223f526360950448bf372b0671afc47e08bc9816f739782568a0a53b4798",
  artifact_size: 269735,
  report: {
    verdict: {
      metric: "log_loss",
      target: null,
      summary: CLASSIFICATION_MODEL.summary,
      beats_baseline: false,
    },
    warnings: [TEST_SAMPLE_WARNING],
    notes: [CALIBRATION_NOTE],
  },
  explanation: {
    available: true,
    reason: null,
    method: "tree_shap",
    unit: "probability",
    explained_output: "tp",
    row_count: 172,
    total_rows: 172,
    notes: [
      NON_CAUSAL_NOTE,
      "解釋的是校準之前的模型輸出",
      "「偏向停損」列的是模型在實際停損的樣本上把停損分數往上推的特徵，是模型的依據，不是虧損的原因",
    ],
    features: [
      {
        feature: "equal_levels_ahead",
        mean_abs: 0.13805628526493957,
        share: 0.0518122619742068,
        mean: -0.022160030611427895,
        direction: 0.6872072799604046,
        missing_share: 0,
      },
      {
        feature: "fvg_size_atr",
        mean_abs: 0.1252696068678658,
        share: 0.04701344582746114,
        mean: 0.006550917946357691,
        direction: null,
        missing_share: 0.25,
      },
    ],
    by_definition: {
      ote_entry_1h: {
        row_count: 13,
        features: [
          {
            feature: "log_ret_1",
            mean_abs: 0.11889604389230161,
            share: 0.04399505475343139,
            mean: -0.08414588500914236,
            direction: null,
            missing_share: 0,
          },
        ],
      },
      silver_bullet_5m: {
        row_count: 107,
        features: [
          {
            feature: "equal_levels_ahead",
            mean_abs: 0.16741650958926751,
            share: 0.06467416535701857,
            mean: 0.008067882126905342,
            direction: 0.8818352718250962,
            missing_share: 0,
          },
        ],
      },
    },
    loss: {
      class: "sl",
      target: null,
      row_count: 117,
      features: [{ feature: "equal_levels_behind", mean: 0.07281588716272473 }],
    },
  },
  gates: { passed: false, checks: FAILED_GATE_CHECKS },
  activation: { passed: false, checks: [...FAILED_GATE_CHECKS, LIBRARY_CHECK] },
  test_reuse: { count: 4, note: TEST_REUSE_NOTE },
  rollback_target: null,
};

export const REGRESSION_DETAIL: ModelDetail = {
  ...CLASSIFICATION_DETAIL,
  ...REGRESSION_MODEL,
  spec: REGRESSION_SPEC,
  report: {
    verdict: {
      metric: "squared_error",
      target: "realized_r_net",
      summary: REGRESSION_MODEL.summary,
      beats_baseline: false,
    },
    warnings: [TEST_SAMPLE_WARNING],
    notes: [],
  },
  explanation: {
    ...CLASSIFICATION_DETAIL.explanation,
    unit: "target",
    explained_output: "realized_r_net",
    notes: [
      NON_CAUSAL_NOTE,
      "「偏向虧損」列的是模型在實際虧損的樣本上把預測往下拉的特徵，是模型的依據，不是虧損的原因",
    ],
    loss: {
      class: null,
      target: "realized_r_net",
      row_count: 119,
      features: [{ feature: "equal_levels_behind", mean: -0.027765463632970312 }],
    },
  },
  gates: { passed: false, checks: FAILED_GATE_CHECKS.slice(0, 2) },
  activation: { passed: false, checks: [...FAILED_GATE_CHECKS.slice(0, 2), LIBRARY_CHECK] },
  test_reuse: { count: 2, note: null },
  rollback_target: null,
};

/** 使用中的模型的明細：每一項檢查都通過。 */
export const ACTIVE_DETAIL: ModelDetail = {
  ...CLASSIFICATION_DETAIL,
  ...ACTIVE_MODEL,
  report: {
    verdict: {
      metric: "log_loss",
      target: null,
      summary: ACTIVE_MODEL.summary,
      beats_baseline: true,
    },
    warnings: [],
    notes: [CALIBRATION_NOTE],
  },
  gates: { passed: true, checks: [{ ...FAILED_GATE_CHECKS[2] }] },
  activation: { passed: true, checks: [{ ...FAILED_GATE_CHECKS[2] }, LIBRARY_CHECK] },
  test_reuse: { count: 1, note: null },
  rollback_target: null,
};

/** 啟用之後後端回傳的明細：同一個模型，變成使用中。 */
export const ACTIVATED_DETAIL: ModelDetail = {
  ...CLASSIFICATION_DETAIL,
  is_active: true,
  activated_at: "2026-12-26T03:00:00Z",
  activated_by: "admin",
};

const SELECTION_INTERVAL = {
  confidence_level: 0.95,
  is_better: null,
  is_positive: false,
};

const IMPROVEMENT_INTERVAL = { confidence_level: 0.95, is_positive: null };

const TEST_CLASS_COUNTS = { sl: 117, tp: 48, timeout: 7 };

export const CLASSIFICATION_METRICS: ClassificationReport = {
  model_id: CLASSIFICATION_MODEL_ID,
  task: "classification",
  sample_counts: { test: 172, train: 705, validation: 154 },
  splits: {
    train: {
      uncalibrated: {
        count: 705,
        tp_rate: 0.31063829787234043,
        mean_predicted_tp: 0.30835223623785324,
        log_loss: 0.21886230132225554,
        brier_multiclass: 0.10178221117165145,
        brier_tp: 0.050737410974585194,
        accuracy: 0.9588652482269504,
        roc_auc_tp: 0.9933385948099291,
        pr_auc_tp: 0.9885186522730322,
        expected_calibration_error_tp: 0.14073441746192775,
        calibration_noise_tp: null,
        class_counts: { sl: 466, tp: 219, timeout: 20 },
        calibration_curve_tp: [
          { count: 353, observed_rate: 0, mean_predicted: 0.030728052690358665 },
          { count: 352, observed_rate: 0.62, mean_predicted: 0.58 },
        ],
      },
      calibrated: null,
      baseline: null,
      comparison: null,
    },
    test: {
      uncalibrated: {
        count: 172,
        tp_rate: 0.27906976744186046,
        mean_predicted_tp: 0.3055565584924857,
        log_loss: 0.8616573015016807,
        brier_multiclass: 0.530359225317684,
        brier_tp: 0.2369052317172828,
        accuracy: 0.5930232558139535,
        roc_auc_tp: 0.502016129032258,
        pr_auc_tp: 0.3200930368115789,
        expected_calibration_error_tp: 0.20309893855167838,
        calibration_noise_tp: null,
        class_counts: TEST_CLASS_COUNTS,
        calibration_curve_tp: [
          { count: 58, observed_rate: 0.16666666666666666, mean_predicted: 0.0668298780812428 },
          { count: 57, observed_rate: 0.4444444444444444, mean_predicted: 0.12083363531566728 },
          { count: 57, observed_rate: 0.2631578947368421, mean_predicted: 0.71 },
        ],
      },
      calibrated: {
        count: 172,
        tp_rate: 0.27906976744186046,
        mean_predicted_tp: 0.292153276235053,
        log_loss: 0.7200745263999256,
        brier_multiclass: 0.4587579400780586,
        brier_tp: 0.20147509600279406,
        accuracy: 0.6802325581395349,
        roc_auc_tp: 0.5275537634408602,
        pr_auc_tp: 0.3366582958508717,
        expected_calibration_error_tp: 0.108816805762965,
        calibration_noise_tp: null,
        class_counts: TEST_CLASS_COUNTS,
        calibration_curve_tp: [
          { count: 58, observed_rate: 0.3888888888888889, mean_predicted: 0.22801293109213225 },
          { count: 57, observed_rate: 0.16666666666666666, mean_predicted: 0.2545162989615735 },
          { count: 57, observed_rate: 0.2982456140350877, mean_predicted: 0.38386932833015047 },
        ],
      },
      baseline: {
        count: 172,
        tp_rate: 0.27906976744186046,
        mean_predicted_tp: 0.3106382978723405,
        log_loss: 0.7528763601449983,
        brier_multiclass: 0.45926616858681246,
        brier_tp: 0.2021864044553465,
        accuracy: 0.6802325581395349,
        roc_auc_tp: 0.5,
        pr_auc_tp: 0.27906976744186046,
        expected_calibration_error_tp: 0.0846610588817417,
        calibration_noise_tp: null,
        class_counts: TEST_CLASS_COUNTS,
        calibration_curve_tp: [
          { count: 172, observed_rate: 0.27906976744186046, mean_predicted: 0.3106382978723404 },
        ],
      },
      comparison: {
        baseline_log_loss: 0.7528763601449983,
        baseline_brier_multiclass: 0.45926616858681246,
        log_loss_skill: 0.043568686017389724,
        brier_skill: 0.0011066099432442966,
        log_loss_improvement: {
          ...IMPROVEMENT_INTERVAL,
          mean: 0.03280183374507237,
          low: -0.0065846032819715725,
          high: 0.08312109383271117,
          is_better: false,
        },
        brier_improvement: {
          ...IMPROVEMENT_INTERVAL,
          mean: 0.0005082285087538364,
          low: -0.012704941532124028,
          high: 0.015385307270380854,
          is_better: false,
        },
      },
    },
  },
  baseline: {
    kind: "class_prior",
    fitted_on: "train",
    probabilities: { sl: 0.6609929078014184, tp: 0.31063829787234043, timeout: 0.028368794326241134 },
    train_probabilities: null,
    values: null,
  },
  calibration: {
    method: "sigmoid",
    fitted_on: "validation",
    parameters: {
      tp: {
        kind: "sigmoid",
        slope: -0.12279446553894534,
        intercept: -1.0088950555108156,
        thresholds: [],
        values: [],
      },
    },
  },
  selection: {
    score: "p_tp",
    split: "test",
    top_share: 0.2,
    count: 172,
    mean_r: -0.605593830007499,
    score_spearman: -0.16047950229114927,
    selected_count: 35,
    selected: {
      ...SELECTION_INTERVAL,
      mean: -0.5948093445848723,
      low: -1.038607923534007,
      high: -0.1340331197282117,
    },
    lift: {
      ...SELECTION_INTERVAL,
      mean: 0.010784485422626597,
      low: -0.44684639013977906,
      high: 0.43986129886437,
    },
    note: null,
  },
  verdict: {
    metric: "log_loss",
    target: null,
    summary: CLASSIFICATION_MODEL.summary,
    beats_baseline: false,
  },
  warnings: [TEST_SAMPLE_WARNING],
  notes: [CALIBRATION_NOTE],
};

export const REGRESSION_METRICS: RegressionReport = {
  model_id: REGRESSION_MODEL_ID,
  task: "regression",
  sample_counts: { test: 172, train: 705, validation: 154 },
  splits: {
    test: {
      realized_r_net: {
        model: {
          count: 172,
          mean_actual: -0.605593830007499,
          mean_predicted: -0.4858385479464116,
          mae: 1.3252621266544322,
          rmse: 1.4472965407057623,
          r2: 0.15213957510226883,
          spearman: 0.4522891446926227,
        },
        baseline: {
          count: 172,
          mean_actual: -0.605593830007499,
          mean_predicted: -0.6192388832907331,
          mae: 1.3014168341864791,
          rmse: 1.571852196048489,
          r2: -0.00007536327935975251,
          spearman: null,
        },
        comparison: {
          baseline_value: -0.6192388832907331,
          baseline_mae: 1.3014168341864791,
          baseline_rmse: 1.571852196048489,
          mae_skill: -0.01832256341056082,
          mae_improvement: {
            ...IMPROVEMENT_INTERVAL,
            mean: -0.02384529246795325,
            low: -0.14019661692487148,
            high: 0.10086878277468996,
            is_better: false,
          },
          squared_error_improvement: {
            ...IMPROVEMENT_INTERVAL,
            mean: 0.37605204948359056,
            low: -0.016057819100647505,
            high: 0.8180440746730242,
            is_better: false,
          },
        },
      },
      bars_held: {
        model: {
          count: 172,
          mean_actual: 13.069767441860465,
          mean_predicted: 12.934486291832936,
          mae: 11.465113837982368,
          rmse: 18.10085484265907,
          r2: 0.3032463830440394,
          spearman: 0.493459841506247,
        },
        baseline: null,
        comparison: {
          baseline_value: 13.136170212765958,
          baseline_mae: 14.451806036615539,
          baseline_rmse: 21.68510382448172,
          mae_skill: 0.2066656714784294,
          mae_improvement: {
            ...IMPROVEMENT_INTERVAL,
            mean: 2.9866921986331674,
            low: 1.4613403143277957,
            high: 4.452609155472047,
            is_better: true,
          },
          squared_error_improvement: null,
        },
      },
    },
  },
  baseline: {
    kind: "training_mean",
    fitted_on: "train",
    probabilities: null,
    train_probabilities: null,
    values: { realized_r_net: -0.6192388832907331, bars_held: 13.136170212765958 },
  },
  calibration: null,
  selection: {
    score: "expected_r",
    split: "test",
    top_share: 0.2,
    count: 172,
    mean_r: -0.605593830007499,
    score_spearman: 0.4522891446926227,
    selected_count: 35,
    selected: null,
    lift: null,
    note: "所有樣本的分數都相同，沒有辦法排序",
  },
  verdict: {
    metric: "squared_error",
    target: "realized_r_net",
    summary: REGRESSION_MODEL.summary,
    beats_baseline: false,
  },
  warnings: [TEST_SAMPLE_WARNING],
  notes: [],
};

const NO_REGRESSION_OUTPUT = {
  expected_r: null,
  expected_mfe_r: null,
  expected_mae_r: null,
  expected_bars_held: null,
};

/** 測試集裡被解釋到的一筆：有各特徵的貢獻。 */
export const TEST_PREDICTION: Prediction = {
  setup_id: "0b95c904af3824fad2115114",
  symbol: "BTC-USDT-SWAP",
  timeframe: "5m",
  definition: "silver_bullet_5m",
  direction: "long",
  detected_at: "2026-11-03T19:25:00Z",
  split: "test",
  setup_score: 0.38386932833015047,
  probability_tp: 0.38386932833015047,
  probability_sl: 0.6066370189720278,
  probability_timeout: 0.009493652697821691,
  risk_score: 0.6066370189720278,
  confidence: 0.349213358168435,
  ...NO_REGRESSION_OUTPUT,
  contributions: [
    { feature: "equal_levels_ahead", value: 18, contribution: 0.2231757111066402 },
    { feature: "range_atr", value: null, contribution: -0.15005532354985196 },
  ],
  actual: { outcome: "tp_first", realized_r_net: 0.7870840058399222 },
};

/** 訓練集的一筆：沒有貢獻。 */
export const TRAIN_PREDICTION: Prediction = {
  ...TEST_PREDICTION,
  setup_id: "90189de4688d4bbb9427993e",
  direction: "short",
  detected_at: "2026-04-05T14:20:00Z",
  split: "train",
  setup_score: 0.4158689074860712,
  probability_tp: 0.4158689074860712,
  probability_sl: 0.5715698867239555,
  probability_timeout: 0.01256120578997335,
  contributions: null,
  actual: { outcome: "sl_first", realized_r_net: -1.9387764779591676 },
};

/** Expected R 模型的一筆預測：沒有機率，只有各目標的預測值。 */
export const REGRESSION_PREDICTION: Prediction = {
  ...TEST_PREDICTION,
  setup_id: "5e83ae3a70a74f2eec12dfef",
  symbol: "ETH-USDT-SWAP",
  timeframe: "1H",
  definition: "breaker_retest_1h",
  direction: "short",
  detected_at: "2026-11-17T16:00:00Z",
  setup_score: 0.5728980527549393,
  probability_tp: null,
  probability_sl: null,
  probability_timeout: null,
  risk_score: null,
  confidence: null,
  expected_r: 0.5728980527549393,
  expected_mfe_r: 1.284496905675096,
  expected_mae_r: 0.6780220430366303,
  expected_bars_held: 13.577273673165234,
  contributions: [{ feature: "risk_pct", value: 1.2078387458006785, contribution: 0.21473128384560403 }],
  actual: { outcome: "sl_first", realized_r_net: -1.0999510105692558 },
};

export const PREDICTIONS: Prediction[] = [TEST_PREDICTION, { ...TEST_PREDICTION, setup_id: "e486264d644edc00e056c3d7", contributions: null }];

export const PREDICTIONS_META: PredictionsMeta = { total: 2, limit: 25, offset: 0 };

function failure(status: number, code: string, message: string, details: unknown): StubResponse {
  return { status, body: { success: false, data: null, error: { code, message, details }, meta: null } };
}

/** 啟用被拒絕時後端實際的回應：`details.checks` 列出每一項檢查。 */
export const GATES_FAILED_RESPONSE: StubResponse = failure(
  409,
  "MODEL_GATES_FAILED",
  "模型 setup-outcome-rf v1 有 3 項啟用的檢查沒有通過，不能啟用",
  {
    checks: [
      ...FAILED_GATE_CHECKS,
      LIBRARY_CHECK,
      { name: "artifact_checksum", passed: true, detail: "模型檔的內容與登錄時的檢查碼相符" },
    ],
  },
);

export const NOT_ACTIVE_RESPONSE: StubResponse = failure(
  409,
  "MODEL_NOT_ACTIVE",
  "模型 setup-outcome-rf v1 目前不是使用中",
  null,
);

/** 訓練已經完成時，重新執行實際的回應。 */
export const ALREADY_SUCCEEDED_RESPONSE: StubResponse = failure(
  409,
  "TRAINING_ALREADY_SUCCEEDED",
  "訓練工作已經完成，模型已登錄；要換設定或資料，請建立新的訓練工作",
  null,
);
