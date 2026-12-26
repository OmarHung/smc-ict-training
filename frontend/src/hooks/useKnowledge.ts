import { useQuery, type UseMutationResult, type UseQueryResult } from "@tanstack/react-query";

import {
  approveKnowledgeSource,
  createKnowledgeSource,
  getKnowledgeSource,
  getKnowledgeSources,
  revokeKnowledgeSource,
  searchKnowledge,
} from "@/services/knowledgeApi";
import type {
  KnowledgeHit,
  KnowledgeSource,
  KnowledgeSourceDetail,
  KnowledgeSourceRequest,
} from "@/types/knowledge";

import { useCommand } from "./useAgents";

const ROOT = "knowledge";

export const KNOWLEDGE_QUERY_KEYS = {
  all: [ROOT],
  sources: [ROOT, "sources"],
  source: (id: string) => [ROOT, "source", id],
  search: (query: string) => [ROOT, "search", query],
} as const;

export function useKnowledgeSources(): UseQueryResult<KnowledgeSource[]> {
  return useQuery({
    queryKey: KNOWLEDGE_QUERY_KEYS.sources,
    queryFn: ({ signal }) => getKnowledgeSources(signal),
    retry: false,
  });
}

export function useKnowledgeSource(id: string): UseQueryResult<KnowledgeSourceDetail> {
  return useQuery({
    queryKey: KNOWLEDGE_QUERY_KEYS.source(id),
    queryFn: ({ signal }) => getKnowledgeSource(id, signal),
    retry: false,
  });
}

/** 檢索；還沒有輸入（null）時不查詢。 */
export function useKnowledgeSearch(query: string | null): UseQueryResult<KnowledgeHit[]> {
  return useQuery({
    queryKey: KNOWLEDGE_QUERY_KEYS.search(query ?? ""),
    queryFn: ({ signal }) => searchKnowledge(query ?? "", signal),
    enabled: query !== null,
    retry: false,
  });
}

export function useCreateKnowledgeSource(): UseMutationResult<
  KnowledgeSource,
  Error,
  KnowledgeSourceRequest
> {
  return useCommand(createKnowledgeSource, KNOWLEDGE_QUERY_KEYS.all);
}

export function useApproveKnowledgeSource(): UseMutationResult<KnowledgeSource, Error, string> {
  return useCommand(approveKnowledgeSource, KNOWLEDGE_QUERY_KEYS.all);
}

export function useRevokeKnowledgeSource(): UseMutationResult<KnowledgeSource, Error, string> {
  return useCommand(revokeKnowledgeSource, KNOWLEDGE_QUERY_KEYS.all);
}
