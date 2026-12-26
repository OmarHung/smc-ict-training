import {
  keepPreviousData,
  useQuery,
  type UseMutationResult,
  type UseQueryResult,
} from "@tanstack/react-query";

import {
  createReflection,
  getDraftReflections,
  getEpisode,
  getEpisodes,
  getReflection,
  retryReflection,
  reviewReflection,
  searchMemory,
  type ReflectionAction,
} from "@/services/memoryApi";
import type {
  EpisodeQuery,
  MemoryEpisode,
  MemoryEpisodeDetail,
  MemoryReflection,
  MemoryReflectionDetail,
  MemorySearchResult,
} from "@/types/memory";

import { statusesOf, statusOf, useCommand, usePolledQuery } from "./useAgents";

const ROOT = "memory";

export const MEMORY_QUERY_KEYS = {
  all: [ROOT],
  episodes: (query: EpisodeQuery) => [ROOT, "episodes", query],
  episode: (id: string) => [ROOT, "episode", id],
  drafts: [ROOT, "drafts"],
  reflection: (id: string) => [ROOT, "reflection", id],
  search: (query: string) => [ROOT, "search", query],
} as const;

export function useEpisodes(query: EpisodeQuery): UseQueryResult<MemoryEpisode[]> {
  return useQuery({
    queryKey: MEMORY_QUERY_KEYS.episodes(query),
    queryFn: ({ signal }) => getEpisodes(query, signal),
    placeholderData: keepPreviousData,
    retry: false,
  });
}

/** 一個案例；有反思在進行時跟著更新。 */
export function useEpisode(id: string): UseQueryResult<MemoryEpisodeDetail> {
  return usePolledQuery(
    MEMORY_QUERY_KEYS.episode(id),
    (signal) => getEpisode(id, signal),
    (episode) => statusesOf(episode.reflections),
  );
}

export function useDraftReflections(): UseQueryResult<MemoryReflection[]> {
  return useQuery({
    queryKey: MEMORY_QUERY_KEYS.drafts,
    queryFn: ({ signal }) => getDraftReflections(signal),
    retry: false,
  });
}

export function useReflection(id: string): UseQueryResult<MemoryReflectionDetail> {
  return usePolledQuery(
    MEMORY_QUERY_KEYS.reflection(id),
    (signal) => getReflection(id, signal),
    statusOf,
  );
}

/** 檢索；還沒有輸入（null）時不查詢。 */
export function useMemorySearch(query: string | null): UseQueryResult<MemorySearchResult> {
  return useQuery({
    queryKey: MEMORY_QUERY_KEYS.search(query ?? ""),
    queryFn: ({ signal }) => searchMemory(query ?? "", signal),
    enabled: query !== null,
    retry: false,
  });
}

export interface ReflectionStart {
  episodeId: string;
  maxTotalTokens: number;
}

export function useCreateReflection(): UseMutationResult<MemoryReflection, Error, ReflectionStart> {
  return useCommand(
    ({ episodeId, maxTotalTokens }: ReflectionStart) => createReflection(episodeId, maxTotalTokens),
    MEMORY_QUERY_KEYS.all,
  );
}

export function useRetryReflection(): UseMutationResult<MemoryReflection, Error, string> {
  return useCommand(retryReflection, MEMORY_QUERY_KEYS.all);
}

export interface ReflectionReview {
  id: string;
  action: ReflectionAction;
  note: string | null;
}

export function useReviewReflection(): UseMutationResult<
  MemoryReflection,
  Error,
  ReflectionReview
> {
  return useCommand(
    ({ id, action, note }: ReflectionReview) => reviewReflection(id, action, note),
    MEMORY_QUERY_KEYS.all,
  );
}
