import type { UseMutationResult, UseQueryResult } from "@tanstack/react-query";

import {
  getChallenges,
  retrainModel,
  retryChallenge,
  rollbackModel,
} from "@/services/trainingApi";
import type { Challenge, ModelDetail } from "@/types/training";

import { statusesOf, useCommand, usePolledQuery } from "./useAgents";
import { useInvalidateWhenSettled } from "./useInvalidateWhenSettled";
import { TRAINING_QUERY_KEYS } from "./useTraining";

/** 重新訓練完成之後會多一個模型。 */
const QUERIES_CHANGED_BY_CHALLENGE = [TRAINING_QUERY_KEYS.modelLists, TRAINING_QUERY_KEYS.jobs];

export function useChallenges(modelId: string): UseQueryResult<Challenge[]> {
  const query = usePolledQuery(
    TRAINING_QUERY_KEYS.challenges(modelId),
    (signal) => getChallenges(modelId, signal),
    statusesOf,
  );
  const isActive = (query.data ?? []).some(
    ({ status }) => status === "pending" || status === "running",
  );
  useInvalidateWhenSettled(isActive, QUERIES_CHANGED_BY_CHALLENGE);
  return query;
}

export function useRetrainModel(): UseMutationResult<Challenge, Error, string> {
  return useCommand(retrainModel, TRAINING_QUERY_KEYS.all);
}

export function useRetryChallenge(): UseMutationResult<Challenge, Error, string> {
  return useCommand(retryChallenge, TRAINING_QUERY_KEYS.all);
}

export function useRollbackModel(): UseMutationResult<ModelDetail, Error, string> {
  return useCommand(rollbackModel, TRAINING_QUERY_KEYS.all);
}
