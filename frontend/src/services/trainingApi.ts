import { z } from "zod";

import {
  challengeSchema,
  modelDetailSchema,
  modelMetricsSchema,
  modelSchema,
  predictionSchema,
  predictionsMetaSchema,
  trainingJobSchema,
  trainingOptionsSchema,
  type Challenge,
  type Model,
  type ModelDetail,
  type ModelMetrics,
  type ModelQuery,
  type PredictionPage,
  type PredictionQuery,
  type TrainingJob,
  type TrainingJobRequest,
  type TrainingOptions,
} from "@/types/training";

import { apiRequest, apiRequestWithMeta } from "./apiClient";

const TRAINING_PATH = "/api/v1/training";
const JOBS_PATH = `${TRAINING_PATH}/jobs`;
const MODELS_PATH = "/api/v1/models";

const jobListSchema = z.array(trainingJobSchema);
const modelListSchema = z.array(modelSchema);
const challengeListSchema = z.array(challengeSchema);
const predictionListSchema = z.array(predictionSchema);

function modelPath(modelId: string): string {
  return `${MODELS_PATH}/${encodeURIComponent(modelId)}`;
}

/** 可以選的演算法、超參數的範圍與預設值、校準方法、樣本數下限與啟用門檻。 */
export function getTrainingOptions(signal?: AbortSignal): Promise<TrainingOptions> {
  return apiRequest(`${TRAINING_PATH}/options`, trainingOptionsSchema, { signal });
}

/** 建立訓練工作（背景執行），回傳建立的工作。管理金鑰由 proxy 在伺服器端附上。 */
export function requestTraining(request: TrainingJobRequest): Promise<TrainingJob> {
  return apiRequest(JOBS_PATH, trainingJobSchema, { method: "POST", body: request });
}

/**
 * 重新執行沒有完成的訓練：失敗的會回到等待中，等待中 / 執行中的只是重新派送。
 * 已經完成的不能重新執行（409 TRAINING_ALREADY_SUCCEEDED）。管理金鑰由 proxy 在伺服器端附上。
 */
export function retryTraining(jobId: string): Promise<TrainingJob> {
  return apiRequest(`${JOBS_PATH}/${encodeURIComponent(jobId)}/retry`, trainingJobSchema, {
    method: "POST",
  });
}

/** 訓練工作清單，新的在前（後端預設回傳最近 50 個）。 */
export function getTrainingJobs(signal?: AbortSignal): Promise<TrainingJob[]> {
  return apiRequest(JOBS_PATH, jobListSchema, { signal });
}

/** 組出模型清單的路徑；沒有指定的條件不會出現在網址上。 */
export function buildModelsPath(query: ModelQuery): string {
  const params = new URLSearchParams();
  if (query.task !== undefined) {
    params.set("task", query.task);
  }
  if (query.isActive !== undefined) {
    params.set("is_active", String(query.isActive));
  }
  const search = params.toString();
  return search === "" ? MODELS_PATH : `${MODELS_PATH}?${search}`;
}

/** 模型清單，新的在前（後端預設回傳最近 50 個）；每個模型附上測試集上用來比較的數字。 */
export function getModels(query: ModelQuery, signal?: AbortSignal): Promise<Model[]> {
  return apiRequest(buildModelsPath(query), modelListSchema, { signal });
}

/** 單一模型：設定、來源、報告的結論、模型解釋與啟用的檢查。 */
export function getModel(modelId: string, signal?: AbortSignal): Promise<ModelDetail> {
  return apiRequest(modelPath(modelId), modelDetailSchema, { signal });
}

/** 評估報告：各段的指標、與基準的比較、校準與排序結果。 */
export function getModelMetrics(modelId: string, signal?: AbortSignal): Promise<ModelMetrics> {
  return apiRequest(`${modelPath(modelId)}/metrics`, modelMetricsSchema, { signal });
}

/** 組出預測查詢的路徑；沒有指定切分時三段都回傳。 */
export function buildPredictionsPath(modelId: string, query: PredictionQuery): string {
  const params = new URLSearchParams({
    limit: String(query.limit),
    offset: String(query.offset),
  });
  if (query.split !== undefined) {
    params.set("split", query.split);
  }
  return `${modelPath(modelId)}/predictions?${params.toString()}`;
}

/** 一頁預測（分數高的在前），`meta.total` 是符合條件的總筆數。 */
export function getModelPredictions(
  modelId: string,
  query: PredictionQuery,
  signal?: AbortSignal,
): Promise<PredictionPage> {
  return apiRequestWithMeta(
    buildPredictionsPath(modelId, query),
    predictionListSchema,
    predictionsMetaSchema,
    { signal },
  );
}

/**
 * 把模型設為使用中。沒有通過檢查時後端回 409 MODEL_GATES_FAILED，`details.checks` 列出每一項的結果；
 * 同一種模型原本使用中的那一個會同時停用。管理金鑰由 proxy 在伺服器端附上。
 */
export function activateModel(modelId: string): Promise<ModelDetail> {
  return apiRequest(`${modelPath(modelId)}/activate`, modelDetailSchema, { method: "POST" });
}

/** 停用使用中的模型；不是使用中時後端回 409 MODEL_NOT_ACTIVE。 */
export function deactivateModel(modelId: string): Promise<ModelDetail> {
  return apiRequest(`${modelPath(modelId)}/deactivate`, modelDetailSchema, { method: "POST" });
}

/** 把使用中的模型換回上一個；回傳換回來的模型。 */
export function rollbackModel(modelId: string): Promise<ModelDetail> {
  return apiRequest(`${modelPath(modelId)}/rollback`, modelDetailSchema, { method: "POST" });
}

/** 這個模型參加過的比較，新的在前；沒有通過的也在裡面。 */
export function getChallenges(modelId: string, signal?: AbortSignal): Promise<Challenge[]> {
  return apiRequest(`${modelPath(modelId)}/challenges`, challengeListSchema, { signal });
}

/** 用同樣的設定與較新的行情重新訓練，再和原本的模型比較（背景執行）。 */
export function retrainModel(modelId: string): Promise<Challenge> {
  return apiRequest(`${modelPath(modelId)}/challenges`, challengeSchema, {
    method: "POST",
    body: {},
  });
}

/** 重新執行沒有完成的比較；已經完成的步驟不會重做。 */
export function retryChallenge(challengeId: string): Promise<Challenge> {
  const path = `${MODELS_PATH}/challenges/${encodeURIComponent(challengeId)}/retry`;
  return apiRequest(path, challengeSchema, { method: "POST" });
}
