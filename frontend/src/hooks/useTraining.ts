import { useQuery, type UseQueryResult } from "@tanstack/react-query";

import { getTrainingJobs, getTrainingOptions } from "@/services/trainingApi";
import type {
  ModelQuery,
  PredictionQuery,
  TrainingJob,
  TrainingJobStatus,
  TrainingOptions,
} from "@/types/training";

import { useInvalidateWhenSettled } from "./useInvalidateWhenSettled";

/** 模型訓練功能各個查詢的 key，重新整理與失效時共用。 */
export const TRAINING_QUERY_KEYS = {
  /** 訓練頁面讀的所有查詢；「重新整理」用它一次全部重新取得。 */
  all: ["training"],
  options: ["training", "options"],
  jobs: ["training", "jobs"],
  /** 所有模型清單（不論篩選條件）：訓練完成、啟用或停用之後一起重新取得。 */
  modelLists: ["training", "models"],
  models: (query: ModelQuery) => ["training", "models", query],
  /** 所有模型的明細：啟用一個模型會同時停用同一種原本使用中的那一個。 */
  modelDetails: ["training", "model"],
  model: (modelId: string) => ["training", "model", modelId],
  metrics: (modelId: string) => ["training", "metrics", modelId],
  challenges: (modelId: string) => ["training", "challenges", modelId],
  predictions: (modelId: string, query: PredictionQuery) => [
    "training",
    "predictions",
    modelId,
    query,
  ],
} as const;

/** 有訓練還在進行時的輪詢間隔。 */
export const TRAINING_ACTIVE_POLL_INTERVAL_MS = 2_000;

/** 全部結束後每分鐘更新一次，只用來發現其他來源（CLI、其他分頁）建立的工作。 */
export const TRAINING_REFRESH_INTERVAL_MS = 60_000;

/** 取得失敗時改用較短的間隔，後端恢復後畫面會自己跟上。 */
export const TRAINING_RETRY_INTERVAL_MS = 10_000;

/** 可以選的演算法取決於後端安裝的套件，執行期間不會改變；一小時內不重複查詢。 */
const OPTIONS_STALE_TIME_MS = 3_600_000;

const ACTIVE_STATUSES: ReadonlySet<TrainingJobStatus> = new Set(["pending", "running"]);

/** 清單裡是否還有等待中或訓練中的工作。 */
export function hasActiveTrainingJobs(jobs: readonly TrainingJob[] | undefined): boolean {
  return jobs?.some((job) => ACTIVE_STATUSES.has(job.status)) ?? false;
}

/** 下一次更新的間隔：有訓練在進行就每 2 秒輪詢，否則每分鐘一次；失敗時用重試的間隔。 */
export function getTrainingRefetchInterval(
  jobs: readonly TrainingJob[] | undefined,
  hasError: boolean,
): number {
  if (hasError) {
    return TRAINING_RETRY_INTERVAL_MS;
  }
  return hasActiveTrainingJobs(jobs)
    ? TRAINING_ACTIVE_POLL_INTERVAL_MS
    : TRAINING_REFRESH_INTERVAL_MS;
}

/** 建立訓練工作時可以選的內容，以及樣本數下限與啟用門檻。 */
export function useTrainingOptions(): UseQueryResult<TrainingOptions> {
  return useQuery({
    queryKey: TRAINING_QUERY_KEYS.options,
    queryFn: ({ signal }) => getTrainingOptions(signal),
    staleTime: OPTIONS_STALE_TIME_MS,
    retry: false,
  });
}

/** 訂閱訓練工作清單。不做自動重試：輪詢本身就是重試。 */
export function useTrainingJobs(): UseQueryResult<TrainingJob[]> {
  return useQuery({
    queryKey: TRAINING_QUERY_KEYS.jobs,
    queryFn: ({ signal }) => getTrainingJobs(signal),
    refetchInterval: (query) =>
      getTrainingRefetchInterval(query.state.data, query.state.status === "error"),
    retry: false,
  });
}

/**
 * 訓練完成後，內容會跟著改變的查詢：成功的訓練會登錄一個新的模型，
 * 同一個資料集上其他模型的明細也會變（測試集被重複使用的次數）。
 */
const QUERIES_CHANGED_BY_TRAINING = [
  TRAINING_QUERY_KEYS.modelLists,
  TRAINING_QUERY_KEYS.modelDetails,
] as const;

/** 訓練從「進行中」變成「全部結束」時，讓模型清單與已經開著的模型明細重新取得。 */
export function useRefreshWhenTrainingSettles(isTrainingActive: boolean): void {
  useInvalidateWhenSettled(isTrainingActive, QUERIES_CHANGED_BY_TRAINING);
}
