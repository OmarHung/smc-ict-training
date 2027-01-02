import { z } from "zod";

import { analysisRunStatusSchema } from "./analysis";

/**
 * `/api/v1/training/*` 與 `/api/v1/models/*` 的資料契約。
 * 欄位以後端實際的回應為準（backend/app/schemas/training.py）；schema 是唯一來源，型別由它推導。
 *
 * 模型輸出的名稱：
 * - `probability_*` 是停利 / 停損 / 逾時的機率（有校準時是校準後的），不是勝率。
 * - `actual` 是 Setup 成立之後才發生的結果（事後資訊），只供對照。
 *
 * 評估報告與模型解釋（`report`、`explanation`、各切分的指標）是後端以 JSON 儲存的深層結構：
 * 這裡每個欄位都可以缺少或是 null（一律整理成 null），畫面上顯示「沒有資料」；
 * 型別不對才算回應有問題。
 */

/** 訓練與分析是同一種背景工作（backend/app/core/jobs.py）。決定輪詢，所以不接受不認得的值。 */
export const trainingJobStatusSchema = analysisRunStatusSchema;

/** 模型的種類決定報告的結構與畫面，所以不接受不認得的值。 */
export const TRAINING_TASKS = ["classification", "regression"] as const;
export const trainingTaskSchema = z.enum(TRAINING_TASKS);

/** 有預測的三段資料（被剔除的樣本沒有預測）。 */
export const PREDICTION_SPLITS = ["train", "validation", "test"] as const;

export type TrainingTask = (typeof TRAINING_TASKS)[number];
export type PredictionSplit = (typeof PREDICTION_SPLITS)[number];

/** 深層報告裡的欄位：缺少或是 null 都當成「沒有資料」（null）。 */
function lenient<Schema extends z.ZodType>(schema: Schema) {
  return schema.nullish().transform((value) => value ?? null);
}

const optionalNumber = lenient(z.number());
const optionalText = lenient(z.string());
const optionalFlag = lenient(z.boolean());
const optionalTexts = lenient(z.array(z.string()));
const optionalNumbers = lenient(z.record(z.string(), z.number()));

/** 模型或訓練工作使用的資料集版本。 */
export const datasetRefSchema = z.object({
  id: z.string(),
  name: z.string(),
  version: z.number().int(),
});

export const trainingJobSchema = z.object({
  id: z.string(),
  status: trainingJobStatusSchema,
  /** 執行到哪一步（loading / training / explaining / saving）；只有執行中與失敗的工作有值。 */
  stage: z.string().nullable(),
  /** 模型名稱。 */
  name: z.string(),
  task: trainingTaskSchema,
  algorithm: z.string(),
  dataset: datasetRefSchema,
  /** 完整的訓練設定（含後端補上的預設值）。 */
  spec: z.record(z.string(), z.unknown()),
  spec_fingerprint: z.string(),
  training_version: z.string(),
  /** 訓練出來的模型；還沒有成功時是 null。 */
  model_id: z.string().nullable(),
  attempts: z.number().int(),
  error_message: z.string().nullable(),
  requested_by: z.string(),
  created_at: z.string(),
  started_at: z.string().nullable(),
  finished_at: z.string().nullable(),
});

export const gateCheckSchema = z.object({
  /** 檢查項目的代碼；後端之後增加新的項目也照常顯示。 */
  name: z.string(),
  passed: z.boolean(),
  detail: z.string(),
});

/** 啟用門檻的檢查結果。全部通過才可以啟用。 */
export const gatesSchema = z.object({
  passed: z.boolean(),
  checks: z.array(gateCheckSchema),
});

/** `POST /models/{id}/activate` 被拒絕（409 MODEL_GATES_FAILED）時 `error.details` 的格式。 */
export const gateFailureDetailsSchema = z.object({ checks: z.array(gateCheckSchema) });

export const intervalSchema = z.object({
  mean: z.number(),
  low: z.number(),
  high: z.number(),
});

/** 比較各模型時看的幾個數字，全部來自測試集。 */
export const headlineSchema = z.object({
  samples: z.number().int(),
  /** 比較用的損失：`log_loss`（分類）或 `squared_error`（Expected R）。 */
  metric: z.string(),
  model: z.number().nullable(),
  baseline: z.number().nullable(),
  /** 每筆樣本「基準的損失 − 模型的損失」的平均與 95% 信賴區間；整個區間大於 0 才算比基準好。 */
  improvement: intervalSchema.nullable(),
  /** 停利機率的 ECE（分類才有）。 */
  calibration_error: z.number().nullable(),
  /** 排序能力：分類是停利的 ROC AUC，Expected R 是預測與實際淨 R 的等級相關。 */
  ranking: z.number().nullable(),
});

export const modelSchema = z.object({
  id: z.string(),
  name: z.string(),
  version: z.number().int(),
  task: trainingTaskSchema,
  algorithm: z.string(),
  dataset: datasetRefSchema,
  training_job_id: z.string(),
  spec_fingerprint: z.string(),
  training_version: z.string(),
  feature_version: z.string(),
  /** 測試集上是否明確比基準好（信賴區間不包含 0）。 */
  beats_baseline: z.boolean(),
  /** 與基準比較的結論（後端寫好的文字）。 */
  summary: z.string(),
  /** 登錄當下是否通過啟用門檻。 */
  gates_passed: z.boolean(),
  is_active: z.boolean(),
  activated_at: z.string().nullable(),
  activated_by: z.string().nullable(),
  deactivated_at: z.string().nullable(),
  headline: headlineSchema.nullable(),
  mlflow_run_id: z.string().nullable(),
  tracking_error: z.string().nullable(),
  created_by: z.string(),
  created_at: z.string(),
});

/** 區塊拔靴法估計的平均與信賴區間（backend/app/modules/training/metrics.py）。 */
export const bootstrapIntervalSchema = z.object({
  mean: optionalNumber,
  low: optionalNumber,
  high: optionalNumber,
  confidence_level: optionalNumber,
  /** 與基準的比較：整個區間都大於 0。 */
  is_better: optionalFlag,
  /** 排序結果：區間的下限大於 0。 */
  is_positive: optionalFlag,
});

/** 校準曲線的一格：依預測的機率分組之後，那一組的平均預測與實際發生的比例。 */
export const calibrationBinSchema = z.object({
  count: optionalNumber,
  mean_predicted: optionalNumber,
  observed_rate: optionalNumber,
});

/** 一段資料上的分類指標（校準前、校準後或基準）。 */
export const classificationMetricsSchema = z.object({
  count: optionalNumber,
  tp_rate: optionalNumber,
  mean_predicted_tp: optionalNumber,
  log_loss: optionalNumber,
  brier_multiclass: optionalNumber,
  brier_tp: optionalNumber,
  accuracy: optionalNumber,
  roc_auc_tp: optionalNumber,
  pr_auc_tp: optionalNumber,
  expected_calibration_error_tp: optionalNumber,
  /** 機率完全準確時，同樣的分組下 ECE 的期望值：ECE 與它差不多大時，看不出機率有沒有偏差。 */
  calibration_noise_tp: optionalNumber,
  class_counts: optionalNumbers,
  calibration_curve_tp: lenient(z.array(calibrationBinSchema)),
});

export const classificationComparisonSchema = z.object({
  baseline_log_loss: optionalNumber,
  baseline_brier_multiclass: optionalNumber,
  log_loss_skill: optionalNumber,
  brier_skill: optionalNumber,
  log_loss_improvement: lenient(bootstrapIntervalSchema),
  brier_improvement: lenient(bootstrapIntervalSchema),
});

/** 分類模型在一段切分上的結果。沒有做校準的模型沒有 `calibrated`。 */
export const classificationSplitSchema = z.object({
  uncalibrated: lenient(classificationMetricsSchema),
  calibrated: lenient(classificationMetricsSchema),
  baseline: lenient(classificationMetricsSchema),
  /** 比較的是最後會輸出的機率（有校準就是校準後的）。 */
  comparison: lenient(classificationComparisonSchema),
});

export const regressionMetricsSchema = z.object({
  count: optionalNumber,
  mean_actual: optionalNumber,
  mean_predicted: optionalNumber,
  mae: optionalNumber,
  rmse: optionalNumber,
  r2: optionalNumber,
  spearman: optionalNumber,
});

export const regressionComparisonSchema = z.object({
  baseline_value: optionalNumber,
  baseline_mae: optionalNumber,
  baseline_rmse: optionalNumber,
  mae_skill: optionalNumber,
  mae_improvement: lenient(bootstrapIntervalSchema),
  squared_error_improvement: lenient(bootstrapIntervalSchema),
});

/** Expected R 模型的一個目標在一段切分上的結果。 */
export const regressionTargetSchema = z.object({
  model: lenient(regressionMetricsSchema),
  baseline: lenient(regressionMetricsSchema),
  comparison: lenient(regressionComparisonSchema),
});

/** 依分數挑出前一部分的 Setup，它們實際的淨 R（backend/app/modules/training/ranking.py）。 */
export const selectionSchema = z.object({
  /** 用哪個分數排序：`p_tp`（停利機率）或 `expected_r`。 */
  score: optionalText,
  split: optionalText,
  top_share: optionalNumber,
  count: optionalNumber,
  mean_r: optionalNumber,
  score_spearman: optionalNumber,
  selected_count: optionalNumber,
  /** 挑出來的平均淨 R。 */
  selected: lenient(bootstrapIntervalSchema),
  /** 挑出來的平均淨 R − 全部的平均淨 R。 */
  lift: lenient(bootstrapIntervalSchema),
  /** 沒有評估時的原因。 */
  note: optionalText,
});

export const verdictSchema = z.object({
  beats_baseline: optionalFlag,
  metric: optionalText,
  target: optionalText,
  summary: optionalText,
});

export const calibrationRuleSchema = z.object({
  kind: optionalText,
  slope: optionalNumber,
  intercept: optionalNumber,
  thresholds: lenient(z.array(z.number())),
  values: lenient(z.array(z.number())),
});

export const calibrationInfoSchema = z.object({
  method: optionalText,
  fitted_on: optionalText,
  /** 類別 → 那個類別的校準函式。 */
  parameters: lenient(z.record(z.string(), calibrationRuleSchema)),
});

export const baselineInfoSchema = z.object({
  kind: optionalText,
  fitted_on: optionalText,
  /** 分類的基準實際回答的機率（有校準的模型：訓練集的比例再經過同樣的校準）。 */
  probabilities: optionalNumbers,
  /** 分類：訓練集裡各類別的比例。 */
  train_probabilities: optionalNumbers,
  /** Expected R 的基準：訓練集裡各目標的平均。 */
  values: optionalNumbers,
});

const metricsReportBase = {
  model_id: z.string(),
  sample_counts: optionalNumbers,
  baseline: lenient(baselineInfoSchema),
  calibration: lenient(calibrationInfoSchema),
  selection: lenient(selectionSchema),
  verdict: lenient(verdictSchema),
  warnings: optionalTexts,
  notes: optionalTexts,
};

/** `GET /models/{id}/metrics`：`splits` 的結構依模型的種類而不同。 */
export const modelMetricsSchema = z.discriminatedUnion("task", [
  z.object({
    ...metricsReportBase,
    task: z.literal("classification"),
    /** 切分 → 校準前、校準後、基準與比較。 */
    splits: lenient(z.record(z.string(), classificationSplitSchema)),
  }),
  z.object({
    ...metricsReportBase,
    task: z.literal("regression"),
    /** 切分 → 目標 → 模型、基準與比較。 */
    splits: lenient(z.record(z.string(), z.record(z.string(), regressionTargetSchema))),
  }),
]);

/** `GET /models/{id}` 的 `report` 裡，明細畫面直接顯示的部分。 */
export const modelReportSchema = z.object({
  verdict: lenient(verdictSchema),
  warnings: optionalTexts,
  notes: optionalTexts,
});

/** 一個特徵的重要性（SHAP）：只描述模型的依據，不是因果關係。 */
export const featureImportanceSchema = z.object({
  feature: z.string(),
  mean_abs: optionalNumber,
  share: optionalNumber,
  mean: optionalNumber,
  /** 特徵值與它的貢獻之間的等級相關；樣本太少時是 null。 */
  direction: optionalNumber,
  missing_share: optionalNumber,
});

export const definitionExplanationSchema = z.object({
  row_count: optionalNumber,
  features: lenient(z.array(featureImportanceSchema)),
});

export const lossFeatureSchema = z.object({
  feature: z.string(),
  mean: optionalNumber,
});

/** 模型在實際停損（分類）或實際虧損（Expected R）的樣本上依據的特徵。 */
export const lossExplanationSchema = z.object({
  class: optionalText,
  target: optionalText,
  row_count: optionalNumber,
  features: lenient(z.array(lossFeatureSchema)),
});

/** 模型解釋（backend/app/modules/training/explain.py）。解釋失敗時 `available` 是 false 並附上 `reason`。 */
export const explanationSchema = z.object({
  available: optionalFlag,
  reason: optionalText,
  method: optionalText,
  unit: optionalText,
  explained_output: optionalText,
  row_count: optionalNumber,
  total_rows: optionalNumber,
  notes: optionalTexts,
  features: lenient(z.array(featureImportanceSchema)),
  /** Setup 定義 → 那個定義的樣本上最重要的特徵。 */
  by_definition: lenient(z.record(z.string(), definitionExplanationSchema)),
  loss: lenient(lossExplanationSchema),
});

export const modelRefSchema = z.object({
  id: z.string(),
  name: z.string(),
  version: z.number().int(),
});

/** 同一段測試集被用來評估過幾個同類的模型。 */
export const splitReuseSchema = z.object({
  count: z.number().int(),
  note: z.string().nullable(),
});

/** `GET /models/{id}`：多了設定、來源、報告、解釋與啟用的檢查。 */
export const modelDetailSchema = modelSchema.extend({
  spec: z.record(z.string(), z.unknown()),
  feature_names: z.array(z.string()),
  /** 訓練當下資料集版本的各模組版本。 */
  dataset_versions: z.record(z.string(), z.string()),
  dataset_checksum: z.string(),
  library_versions: z.record(z.string(), z.string()),
  artifact_checksum: z.string(),
  artifact_size: z.number().int(),
  report: modelReportSchema,
  explanation: explanationSchema,
  /** 登錄當下的檢查結果。 */
  gates: gatesSchema,
  /** 依目前的門檻與執行環境重新檢查的結果；啟用時以這個為準。 */
  activation: gatesSchema,
  test_reuse: splitReuseSchema,
  /** 使用中的模型可以換回哪一個；沒有可以換回的時候是 null。 */
  rollback_target: modelRefSchema.nullable(),
});

/** 一次新舊模型的比較；沒有指定新模型時會先用較新的行情重新訓練。 */
export const challengeSchema = z.object({
  id: z.string(),
  status: trainingJobStatusSchema,
  stage: z.string().nullable(),
  champion: modelRefSchema.nullable(),
  challenger: modelRefSchema.nullable(),
  is_retraining: z.boolean(),
  data_until: z.string().nullable(),
  report: z
    .object({
      checks: z.array(gateCheckSchema),
      since: z.string(),
      /** 這是同一個原模型的第幾次比較。 */
      attempt: z.number().int(),
    })
    .nullable(),
  passed: z.boolean().nullable(),
  error_message: z.string().nullable(),
  created_at: z.string(),
});

export const contributionSchema = z.object({
  feature: z.string(),
  value: z.number().nullable(),
  contribution: z.number(),
});

export const predictionSchema = z.object({
  setup_id: z.string(),
  symbol: z.string(),
  timeframe: z.string(),
  definition: z.string(),
  direction: z.string(),
  detected_at: z.string(),
  /** 這筆樣本在訓練時的角色。只有 test 是模型與校準器都沒看過的資料。 */
  split: z.string(),
  setup_score: z.number(),
  probability_tp: z.number().nullable(),
  probability_sl: z.number().nullable(),
  probability_timeout: z.number().nullable(),
  risk_score: z.number().nullable(),
  confidence: z.number().nullable(),
  expected_r: z.number().nullable(),
  expected_mfe_r: z.number().nullable(),
  expected_mae_r: z.number().nullable(),
  expected_bars_held: z.number().nullable(),
  /** 貢獻最大的幾個特徵；只有測試集裡被解釋到的樣本才有。 */
  contributions: z.array(contributionSchema).nullable(),
  /** Setup 實際的結果：成立之後才發生的事（事後資訊）。 */
  actual: z.object({
    outcome: z.string(),
    realized_r_net: z.number().nullable(),
  }),
});

/** `/models/{id}/predictions` 的 `meta`：分頁資訊。 */
export const predictionsMetaSchema = z.object({
  total: z.number().int(),
  limit: z.number().int(),
  offset: z.number().int(),
});

export const paramOptionSchema = z.object({
  name: z.string(),
  /** `integer` 或 `number`。 */
  kind: z.string(),
  minimum: z.number(),
  maximum: z.number(),
  default: z.number(),
});

export const algorithmOptionSchema = z.object({
  name: z.string(),
  tasks: z.array(z.string()),
  is_available: z.boolean(),
  unavailable_reason: z.string().nullable(),
  params: z.array(paramOptionSchema),
});

/** `GET /training/options`：建立訓練工作時可以選的內容，以及啟用門檻與樣本數下限。 */
export const trainingOptionsSchema = z.object({
  training_version: z.string(),
  tasks: z.array(z.string()),
  algorithms: z.array(algorithmOptionSchema),
  calibration_methods: z.array(z.string()),
  class_weights: z.array(z.string()),
  /** 模型的種類 → 沒有指定時使用的校準方法。 */
  default_calibration: z.record(z.string(), z.string()),
  default_seed: z.number().int(),
  minimum_samples: z.record(z.string(), z.number()),
  gates: z.record(z.string(), z.number()),
});

export type TrainingJobStatus = z.infer<typeof trainingJobStatusSchema>;
export type DatasetRef = z.infer<typeof datasetRefSchema>;
export type TrainingJob = z.infer<typeof trainingJobSchema>;
export type GateCheck = z.infer<typeof gateCheckSchema>;
export type Gates = z.infer<typeof gatesSchema>;
export type Interval = z.infer<typeof intervalSchema>;
export type Headline = z.infer<typeof headlineSchema>;
export type Model = z.infer<typeof modelSchema>;
export type BootstrapInterval = z.infer<typeof bootstrapIntervalSchema>;
export type CalibrationBin = z.infer<typeof calibrationBinSchema>;
export type ClassificationMetrics = z.infer<typeof classificationMetricsSchema>;
export type ClassificationComparison = z.infer<typeof classificationComparisonSchema>;
export type ClassificationSplit = z.infer<typeof classificationSplitSchema>;
export type RegressionMetrics = z.infer<typeof regressionMetricsSchema>;
export type RegressionComparison = z.infer<typeof regressionComparisonSchema>;
export type RegressionTarget = z.infer<typeof regressionTargetSchema>;
export type Selection = z.infer<typeof selectionSchema>;
export type Verdict = z.infer<typeof verdictSchema>;
export type CalibrationInfo = z.infer<typeof calibrationInfoSchema>;
export type CalibrationRule = z.infer<typeof calibrationRuleSchema>;
export type BaselineInfo = z.infer<typeof baselineInfoSchema>;
export type ModelMetrics = z.infer<typeof modelMetricsSchema>;
export type ClassificationReport = Extract<ModelMetrics, { task: "classification" }>;
export type RegressionReport = Extract<ModelMetrics, { task: "regression" }>;
export type ModelReport = z.infer<typeof modelReportSchema>;
export type FeatureImportance = z.infer<typeof featureImportanceSchema>;
export type DefinitionExplanation = z.infer<typeof definitionExplanationSchema>;
export type LossExplanation = z.infer<typeof lossExplanationSchema>;
export type Explanation = z.infer<typeof explanationSchema>;
export type ModelDetail = z.infer<typeof modelDetailSchema>;
export type Challenge = z.infer<typeof challengeSchema>;
export type Contribution = z.infer<typeof contributionSchema>;
export type Prediction = z.infer<typeof predictionSchema>;
export type PredictionsMeta = z.infer<typeof predictionsMetaSchema>;
export type ParamOption = z.infer<typeof paramOptionSchema>;
export type AlgorithmOption = z.infer<typeof algorithmOptionSchema>;
export type TrainingOptions = z.infer<typeof trainingOptionsSchema>;

/** `POST /api/v1/training/jobs` 的 `spec`。沒有列出的欄位由後端使用預設值。 */
export interface TrainingSpecRequest {
  task: TrainingTask;
  algorithm: string;
  /** 只有使用者填了的超參數；其餘由後端補上預設值。 */
  params?: Record<string, number>;
  calibration?: string;
  class_weight?: string;
  use_sample_weight: boolean;
  seed?: number;
}

/** `POST /api/v1/training/jobs` 的 body。 */
export interface TrainingJobRequest {
  /** 模型名稱；同名的模型已經存在時，訓練出來的是它的下一個版本。 */
  name: string;
  dataset_version_id: string;
  spec: TrainingSpecRequest;
}

/** `GET /api/v1/models` 的查詢條件；沒有指定的條件不會出現在網址上。 */
export interface ModelQuery {
  task?: TrainingTask;
  isActive?: boolean;
}

/** `GET /api/v1/models/{id}/predictions` 的查詢條件。 */
export interface PredictionQuery {
  /** 只看這一段；省略時三段都回傳。 */
  split?: PredictionSplit;
  /** 一頁幾筆（後端上限 1000）。 */
  limit: number;
  /** 從第幾筆開始（由 0 起算）。 */
  offset: number;
}

/** 一頁預測，連同符合條件的總筆數。 */
export interface PredictionPage {
  data: Prediction[];
  meta: PredictionsMeta;
}
