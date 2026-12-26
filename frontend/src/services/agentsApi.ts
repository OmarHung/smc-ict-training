import { z } from "zod";

import {
  agentOptionsSchema,
  agentRunDetailSchema,
  agentRunSchema,
  evaluationDetailSchema,
  evaluationSchema,
  observationDetailSchema,
  observationSchema,
  rawSpecSchema,
  reviewComparisonSchema,
  reviewSetDetailSchema,
  reviewSetSchema,
  type AgentOptions,
  type AgentRun,
  type AgentRunDetail,
  type Evaluation,
  type EvaluationDetail,
  type EvaluationRequest,
  type Observation,
  type ObservationDetail,
  type ObservationRequest,
  type RawSpec,
  type ReviewComparison,
  type ReviewRequest,
  type ReviewSet,
  type ReviewSetDetail,
  type RunQuery,
} from "@/types/agents";

import { apiRequest } from "./apiClient";

const AGENTS_PATH = "/api/v1/agents";
const REVIEWS_PATH = `${AGENTS_PATH}/review-sets`;
const OBSERVATIONS_PATH = `${AGENTS_PATH}/observations`;
const EVALUATIONS_PATH = `${AGENTS_PATH}/evaluations`;
const BACKTESTS_PATH = "/api/v1/backtests";

/** 清單一次取幾筆（後端沒有分頁，只回傳最近建立的這麼多筆）。 */
export const AGENT_LIST_LIMIT = 50;

const runListSchema = z.array(agentRunSchema);

function item(base: string, id: string): string {
  return `${base}/${encodeURIComponent(id)}`;
}

/** 目前啟用的 LLM，以及審查與旁觀的上限。 */
export function getAgentOptions(signal?: AbortSignal): Promise<AgentOptions> {
  return apiRequest(`${AGENTS_PATH}/options`, agentOptionsSchema, { signal });
}

// ---- 審查 ----

/** 後端的審查清單也包含旁觀，所以多取一些再挑出審查。 */
const REVIEW_FETCH_LIMIT = 200;

/** 審查清單（不含旁觀），新的在前。 */
export async function getReviewSets(signal?: AbortSignal): Promise<ReviewSet[]> {
  const path = `${REVIEWS_PATH}?limit=${REVIEW_FETCH_LIMIT}`;
  const records = await apiRequest(path, z.array(reviewSetSchema), { signal });
  return records.filter((record) => record.account_id === null);
}

export function getReviewSet(id: string, signal?: AbortSignal): Promise<ReviewSetDetail> {
  return apiRequest(item(REVIEWS_PATH, id), reviewSetDetailSchema, { signal });
}

/** 建立審查。**啟用真正的 LLM 時會產生費用**；呼叫端要先請使用者確認。 */
export function createReviewSet(request: ReviewRequest): Promise<ReviewSet> {
  return apiRequest(REVIEWS_PATH, reviewSetSchema, { method: "POST", body: request });
}

/** 接著做沒有完成的審查；已經審查過的 Setup 不會再問一次。 */
export function retryReviewSet(id: string): Promise<ReviewSet> {
  return apiRequest(`${item(REVIEWS_PATH, id)}/retry`, reviewSetSchema, { method: "POST" });
}

export function buildRunsPath(reviewSetId: string, query: RunQuery): string {
  const params = new URLSearchParams({
    limit: String(query.limit),
    offset: String(query.offset),
  });
  if (query.outcome !== undefined) {
    params.set("outcome", query.outcome);
  }
  return `${item(REVIEWS_PATH, reviewSetId)}/runs?${params.toString()}`;
}

/** 一份審查（或旁觀）裡每個 Setup 的結論。 */
export function getAgentRuns(
  reviewSetId: string,
  query: RunQuery,
  signal?: AbortSignal,
): Promise<AgentRun[]> {
  return apiRequest(buildRunsPath(reviewSetId, query), runListSchema, { signal });
}

/** 一個 Setup 的完整紀錄：每個角色的報告、對話與工具呼叫。 */
export function getAgentRun(id: string, signal?: AbortSignal): Promise<AgentRunDetail> {
  return apiRequest(item(`${AGENTS_PATH}/runs`, id), agentRunDetailSchema, { signal });
}

export function buildComparePath(ids: readonly string[]): string {
  const params = new URLSearchParams(ids.map((id) => ["ids", id]));
  return `${REVIEWS_PATH}/compare?${params.toString()}`;
}

/** 比較同一組 Setup 的幾份審查；第一份是基準。只讀取紀錄，不呼叫 LLM。 */
export function compareReviewSets(
  ids: readonly string[],
  signal?: AbortSignal,
): Promise<ReviewComparison> {
  return apiRequest(buildComparePath(ids), reviewComparisonSchema, { signal });
}

/** 一個回測的完整設定，原樣取回（建立審查時要送回同一份設定）。 */
export async function getBacktestSpec(backtestId: string, signal?: AbortSignal): Promise<RawSpec> {
  const schema = z.object({ spec: rawSpecSchema });
  const { spec } = await apiRequest(item(BACKTESTS_PATH, backtestId), schema, { signal });
  return spec;
}

const BACKTEST_NAME_LENGTH = 64;
const REPLAY_SUFFIX = "-replay";

/** 重播回測的名稱：審查的名稱加上 `-replay`，不超過後端允許的長度。 */
export function buildReplayName(reviewName: string): string {
  return `${reviewName.slice(0, BACKTEST_NAME_LENGTH - REPLAY_SUFFIX.length)}${REPLAY_SUFFIX}`;
}

/** 用這份審查過濾同一個策略並重新回測，回傳回測的編號。只讀取紀錄，不呼叫 LLM。 */
export async function createReplayBacktest(
  review: Pick<ReviewSetDetail, "id" | "name" | "spec">,
): Promise<string> {
  const { id } = await apiRequest(BACKTESTS_PATH, z.object({ id: z.string() }), {
    method: "POST",
    body: {
      name: buildReplayName(review.name),
      spec: { ...review.spec, llm_reviews: [{ review_set_id: review.id }] },
    },
  });
  return id;
}

// ---- 旁觀 ----

export function getObservations(signal?: AbortSignal): Promise<Observation[]> {
  const path = `${OBSERVATIONS_PATH}?limit=${AGENT_LIST_LIMIT}`;
  return apiRequest(path, z.array(observationSchema), { signal });
}

export function getObservation(id: string, signal?: AbortSignal): Promise<ObservationDetail> {
  return apiRequest(item(OBSERVATIONS_PATH, id), observationDetailSchema, { signal });
}

/** 開始旁觀。**之後每個新的 Setup 都會呼叫 LLM**；呼叫端要先請使用者確認。 */
export function createObservation(request: ObservationRequest): Promise<Observation> {
  return apiRequest(OBSERVATIONS_PATH, observationSchema, { method: "POST", body: request });
}

/** 停止之後不能恢復；模擬交易不受影響。 */
export function stopObservation(id: string): Promise<Observation> {
  return apiRequest(`${item(OBSERVATIONS_PATH, id)}/stop`, observationSchema, { method: "POST" });
}

/** 恢復失敗的旁觀；停下來的期間已經到期的 Setup 記成錯過。 */
export function resumeObservation(id: string): Promise<Observation> {
  return apiRequest(`${item(OBSERVATIONS_PATH, id)}/resume`, observationSchema, { method: "POST" });
}

// ---- 題庫評估 ----

export function getEvaluations(signal?: AbortSignal): Promise<Evaluation[]> {
  const path = `${EVALUATIONS_PATH}?limit=${AGENT_LIST_LIMIT}`;
  return apiRequest(path, z.array(evaluationSchema), { signal });
}

export function getEvaluation(id: string, signal?: AbortSignal): Promise<EvaluationDetail> {
  return apiRequest(item(EVALUATIONS_PATH, id), evaluationDetailSchema, { signal });
}

/** 建立評估。**啟用真正的 LLM 時會產生費用**；呼叫端要先請使用者確認。 */
export function createEvaluation(request: EvaluationRequest): Promise<Evaluation> {
  return apiRequest(EVALUATIONS_PATH, evaluationSchema, { method: "POST", body: request });
}

/** 接著做沒有完成的評估；做完的題目不會再問一次。 */
export function retryEvaluation(id: string): Promise<Evaluation> {
  return apiRequest(`${item(EVALUATIONS_PATH, id)}/retry`, evaluationSchema, { method: "POST" });
}
