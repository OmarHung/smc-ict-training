import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
  type UseMutationResult,
  type UseQueryResult,
} from "@tanstack/react-query";

import {
  compareReviewSets,
  createEvaluation,
  createObservation,
  createReplayBacktest,
  createReviewSet,
  getAgentOptions,
  getAgentRun,
  getAgentRuns,
  getBacktestSpec,
  getEvaluation,
  getEvaluations,
  getObservation,
  getObservations,
  getReviewSet,
  getReviewSets,
  resumeObservation,
  retryEvaluation,
  retryReviewSet,
  stopObservation,
} from "@/services/agentsApi";
import { ApiError, isNotFoundError } from "@/services/apiError";
import type {
  AgentOptions,
  AgentRun,
  AgentRunDetail,
  Evaluation,
  EvaluationDetail,
  EvaluationRequest,
  Observation,
  ObservationDetail,
  ObservationRequest,
  RawSpec,
  ReviewComparison,
  ReviewRequest,
  ReviewSet,
  ReviewSetDetail,
  RunQuery,
} from "@/types/agents";

import { BACKTEST_QUERY_KEYS } from "./useBacktests";

const ROOT = "agents";

/** LLM 功能各個查詢的 key；改變任何一項之後用 `all` 一次全部失效。 */
export const AGENT_QUERY_KEYS = {
  all: [ROOT],
  options: [ROOT, "options"],
  reviews: [ROOT, "reviews"],
  review: (id: string) => [ROOT, "review", id],
  runs: (reviewSetId: string, query: RunQuery) => [ROOT, "runs", reviewSetId, query],
  run: (id: string) => [ROOT, "run", id],
  comparison: (ids: readonly string[]) => [ROOT, "comparison", ids],
  observations: [ROOT, "observations"],
  observation: (id: string) => [ROOT, "observation", id],
  evaluations: [ROOT, "evaluations"],
  evaluation: (id: string) => [ROOT, "evaluation", id],
} as const;

/** 有工作在進行時的輪詢間隔。一個 Setup 要半分鐘以上，不需要更頻繁。 */
export const AGENT_ACTIVE_POLL_MS = 5_000;
/** 旁觀中：排程每幾分鐘才檢查一次。 */
export const AGENT_OBSERVING_POLL_MS = 30_000;
export const AGENT_IDLE_POLL_MS = 60_000;
export const AGENT_RETRY_POLL_MS = 10_000;

/** 依狀態決定多久更新一次；沒有任何工作在進行時每分鐘一次。 */
export function getAgentPollInterval(statuses: readonly string[]): number {
  if (statuses.some((status) => status === "pending" || status === "running")) {
    return AGENT_ACTIVE_POLL_MS;
  }
  return statuses.includes("observing") ? AGENT_OBSERVING_POLL_MS : AGENT_IDLE_POLL_MS;
}

/** 失敗之後多久再試一次；找不到（404）的再問幾次答案都一樣，不再試。 */
export function getAgentRetryInterval(error: unknown): number | false {
  return error instanceof ApiError && isNotFoundError(error) ? false : AGENT_RETRY_POLL_MS;
}

type Fetcher<Data> = (signal: AbortSignal) => Promise<Data>;
interface HasStatus {
  status: string;
}

/** 會自動更新的查詢：間隔由資料裡的狀態決定。 */
export function usePolledQuery<Data>(
  queryKey: readonly unknown[],
  fetcher: Fetcher<Data>,
  listStatuses: (data: Data) => readonly string[],
  enabled = true,
): UseQueryResult<Data> {
  return useQuery<Data>({
    queryKey,
    enabled,
    queryFn: ({ signal }) => fetcher(signal),
    refetchInterval: ({ state }) => {
      if (state.status === "error") {
        return getAgentRetryInterval(state.error);
      }
      return getAgentPollInterval(state.data === undefined ? [] : listStatuses(state.data));
    },
    retry: false,
  });
}

export const statusesOf = (records: readonly HasStatus[]) => records.map(({ status }) => status);
export const statusOf = (record: HasStatus) => [record.status];

/** 目前啟用的是哪一個 LLM。會不會花錢看它，所以每次進到頁面都重新取得。 */
export function useAgentOptions(): UseQueryResult<AgentOptions> {
  return useQuery({
    queryKey: AGENT_QUERY_KEYS.options,
    queryFn: ({ signal }) => getAgentOptions(signal),
    retry: false,
  });
}

export function useReviewSets(): UseQueryResult<ReviewSet[]> {
  return usePolledQuery(AGENT_QUERY_KEYS.reviews, getReviewSets, statusesOf);
}

/** 一份審查；還不知道是哪一份（null）時不查詢。旁觀也可以用它讀取名稱與設定。 */
export function useReviewSet(id: string | null): UseQueryResult<ReviewSetDetail> {
  return usePolledQuery(
    AGENT_QUERY_KEYS.review(id ?? ""),
    (signal) => getReviewSet(id ?? "", signal),
    statusOf,
    id !== null,
  );
}

/** 一份審查（或旁觀）的一頁結論。還在進行時跟著它的狀態更新。 */
export function useAgentRuns(
  reviewSetId: string,
  query: RunQuery,
  status: string,
): UseQueryResult<AgentRun[]> {
  return useQuery({
    queryKey: AGENT_QUERY_KEYS.runs(reviewSetId, query),
    queryFn: ({ signal }) => getAgentRuns(reviewSetId, query, signal),
    placeholderData: keepPreviousData,
    refetchInterval: getAgentPollInterval([status]),
    retry: false,
  });
}

/** 一個 Setup 的完整紀錄；存下來之後不會再改變。 */
export function useAgentRun(id: string): UseQueryResult<AgentRunDetail> {
  return useQuery({
    queryKey: AGENT_QUERY_KEYS.run(id),
    queryFn: ({ signal }) => getAgentRun(id, signal),
    staleTime: Number.POSITIVE_INFINITY,
    retry: false,
  });
}

/** 比較幾份審查；少於兩份時不查詢。 */
export function useReviewComparison(ids: readonly string[]): UseQueryResult<ReviewComparison> {
  return useQuery({
    queryKey: AGENT_QUERY_KEYS.comparison(ids),
    queryFn: ({ signal }) => compareReviewSets(ids, signal),
    enabled: ids.length > 1,
    retry: false,
  });
}

export function useObservations(): UseQueryResult<Observation[]> {
  return usePolledQuery(AGENT_QUERY_KEYS.observations, getObservations, statusesOf);
}

export function useObservation(id: string): UseQueryResult<ObservationDetail> {
  return usePolledQuery(
    AGENT_QUERY_KEYS.observation(id),
    (signal) => getObservation(id, signal),
    statusOf,
  );
}

export function useEvaluations(): UseQueryResult<Evaluation[]> {
  return usePolledQuery(AGENT_QUERY_KEYS.evaluations, getEvaluations, statusesOf);
}

export function useEvaluation(id: string): UseQueryResult<EvaluationDetail> {
  return usePolledQuery(
    AGENT_QUERY_KEYS.evaluation(id),
    (signal) => getEvaluation(id, signal),
    statusOf,
  );
}

/**
 * 會改變後端狀態的操作。不論成功或失敗都重新取得相關的查詢：
 * 被拒絕時（例如其實已經停止），畫面要回到後端實際的狀態。
 */
export function useCommand<Result, Variables>(
  mutationFn: (variables: Variables) => Promise<Result>,
  invalidated: readonly unknown[],
): UseMutationResult<Result, Error, Variables> {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn,
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: invalidated });
    },
  });
}

/** 建立審查的內容：設定取自一個已經完成的回測。 */
export interface ReviewFromBacktest extends Omit<ReviewRequest, "spec"> {
  backtestId: string;
}

/** 審查的設定不可以引用其他審查，其餘原樣沿用。 */
export function withoutReviews(spec: RawSpec): RawSpec {
  return Object.fromEntries(Object.entries(spec).filter(([key]) => key !== "llm_reviews"));
}

async function requestReview({ backtestId, ...request }: ReviewFromBacktest): Promise<ReviewSet> {
  const spec = await getBacktestSpec(backtestId);
  return createReviewSet({ ...request, spec: withoutReviews(spec) });
}

export function useCreateReview(): UseMutationResult<ReviewSet, Error, ReviewFromBacktest> {
  return useCommand(requestReview, AGENT_QUERY_KEYS.all);
}

export function useRetryReview(): UseMutationResult<ReviewSet, Error, string> {
  return useCommand(retryReviewSet, AGENT_QUERY_KEYS.all);
}

type ReplaySource = Pick<ReviewSetDetail, "id" | "name" | "spec">;

/** 用審查重播回測；完成之後在回測頁看結果。 */
export function useReplayBacktest(): UseMutationResult<string, Error, ReplaySource> {
  return useCommand(createReplayBacktest, BACKTEST_QUERY_KEYS.jobs);
}

export function useCreateObservation(): UseMutationResult<Observation, Error, ObservationRequest> {
  return useCommand(createObservation, AGENT_QUERY_KEYS.all);
}

export function useStopObservation(): UseMutationResult<Observation, Error, string> {
  return useCommand(stopObservation, AGENT_QUERY_KEYS.all);
}

export function useResumeObservation(): UseMutationResult<Observation, Error, string> {
  return useCommand(resumeObservation, AGENT_QUERY_KEYS.all);
}

export function useCreateEvaluation(): UseMutationResult<Evaluation, Error, EvaluationRequest> {
  return useCommand(createEvaluation, AGENT_QUERY_KEYS.all);
}

export function useRetryEvaluation(): UseMutationResult<Evaluation, Error, string> {
  return useCommand(retryEvaluation, AGENT_QUERY_KEYS.all);
}
