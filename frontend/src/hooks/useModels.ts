import { keepPreviousData, useQuery, type UseQueryResult } from "@tanstack/react-query";

import { getModel, getModelMetrics, getModelPredictions, getModels } from "@/services/trainingApi";
import type {
  Model,
  ModelDetail,
  ModelMetrics,
  ModelQuery,
  PredictionPage,
  PredictionQuery,
} from "@/types/training";

import { TRAINING_QUERY_KEYS, TRAINING_REFRESH_INTERVAL_MS } from "./useTraining";

/**
 * 模型清單（可以依種類或是否使用中篩選）。每分鐘更新一次，用來發現其他來源登錄或啟用的模型；
 * 這一頁自己的訓練完成、啟用與停用會另外讓它立刻重新取得。
 */
export function useModels(query: ModelQuery): UseQueryResult<Model[]> {
  return useQuery({
    queryKey: TRAINING_QUERY_KEYS.models(query),
    queryFn: ({ signal }) => getModels(query, signal),
    refetchInterval: TRAINING_REFRESH_INTERVAL_MS,
    retry: false,
  });
}

/**
 * 單一模型的明細。登錄之後只有「是否使用中」與啟用的檢查會變，所以不輪詢；
 * 啟用、停用與「重新整理」會讓它重新取得。
 */
export function useModel(modelId: string): UseQueryResult<ModelDetail> {
  return useQuery({
    queryKey: TRAINING_QUERY_KEYS.model(modelId),
    queryFn: ({ signal }) => getModel(modelId, signal),
    staleTime: Number.POSITIVE_INFINITY,
    retry: false,
  });
}

/** 模型的評估報告。登錄之後內容不會再變，所以不重新取得。 */
export function useModelMetrics(modelId: string): UseQueryResult<ModelMetrics> {
  return useQuery({
    queryKey: TRAINING_QUERY_KEYS.metrics(modelId),
    queryFn: ({ signal }) => getModelMetrics(modelId, signal),
    staleTime: Number.POSITIVE_INFINITY,
    retry: false,
  });
}

/**
 * 模型的一頁預測。換頁或換切分時，新的一頁回來之前繼續顯示上一頁
 * （`isPlaceholderData` 為 true），表格與分頁不會閃成空白。
 */
export function useModelPredictions(
  modelId: string,
  query: PredictionQuery,
): UseQueryResult<PredictionPage> {
  return useQuery({
    queryKey: TRAINING_QUERY_KEYS.predictions(modelId, query),
    queryFn: ({ signal }) => getModelPredictions(modelId, query, signal),
    placeholderData: keepPreviousData,
    staleTime: Number.POSITIVE_INFINITY,
    retry: false,
  });
}
