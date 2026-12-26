import { z } from "zod";

import {
  memoryEpisodeDetailSchema,
  memoryEpisodeSchema,
  memoryReflectionDetailSchema,
  memoryReflectionSchema,
  memorySearchSchema,
  type EpisodeQuery,
  type MemoryEpisode,
  type MemoryEpisodeDetail,
  type MemoryReflection,
  type MemoryReflectionDetail,
  type MemorySearchResult,
} from "@/types/memory";

import { apiRequest } from "./apiClient";

const MEMORY_PATH = "/api/v1/memory";
const EPISODES_PATH = `${MEMORY_PATH}/episodes`;
const REFLECTIONS_PATH = `${MEMORY_PATH}/reflections`;

/** 審核一份反思的動作。 */
export type ReflectionAction = "approve" | "reject" | "revoke";

function item(base: string, id: string): string {
  return `${base}/${encodeURIComponent(id)}`;
}

export function buildEpisodesPath(query: EpisodeQuery): string {
  const params = new URLSearchParams({
    limit: String(query.limit),
    offset: String(query.offset),
  });
  if (query.origin !== undefined) {
    params.set("origin", query.origin);
  }
  if (query.definition !== undefined) {
    params.set("definition", query.definition);
  }
  return `${EPISODES_PATH}?${params.toString()}`;
}

export function getEpisodes(query: EpisodeQuery, signal?: AbortSignal): Promise<MemoryEpisode[]> {
  return apiRequest(buildEpisodesPath(query), z.array(memoryEpisodeSchema), { signal });
}

/** 一個案例：當時的決定、後來的結果與反思。 */
export function getEpisode(id: string, signal?: AbortSignal): Promise<MemoryEpisodeDetail> {
  return apiRequest(item(EPISODES_PATH, id), memoryEpisodeDetailSchema, { signal });
}

/** 檢索，與 Agent 使用的索引相同。 */
export function searchMemory(query: string, signal?: AbortSignal): Promise<MemorySearchResult> {
  const params = new URLSearchParams({ q: query });
  return apiRequest(`${MEMORY_PATH}/search?${params.toString()}`, memorySearchSchema, { signal });
}

/** 等待審核的反思，新的在前。 */
export function getDraftReflections(signal?: AbortSignal): Promise<MemoryReflection[]> {
  const path = `${REFLECTIONS_PATH}?review_status=draft`;
  return apiRequest(path, z.array(memoryReflectionSchema), { signal });
}

export function getReflection(id: string, signal?: AbortSignal): Promise<MemoryReflectionDetail> {
  return apiRequest(item(REFLECTIONS_PATH, id), memoryReflectionDetailSchema, { signal });
}

/** 請 LLM 檢討一個案例。**啟用真正的 LLM 時會產生費用**；呼叫端要先請使用者確認。 */
export function createReflection(
  episodeId: string,
  maxTotalTokens: number,
): Promise<MemoryReflection> {
  return apiRequest(`${item(EPISODES_PATH, episodeId)}/reflections`, memoryReflectionSchema, {
    method: "POST",
    body: { max_total_tokens: maxTotalTokens },
  });
}

export function retryReflection(id: string): Promise<MemoryReflection> {
  return apiRequest(`${item(REFLECTIONS_PATH, id)}/retry`, memoryReflectionSchema, {
    method: "POST",
  });
}

/** 核准、退回草稿，或撤回已核准的反思。撤回沒有補充說明。 */
export function reviewReflection(
  id: string,
  action: ReflectionAction,
  note: string | null,
): Promise<MemoryReflection> {
  return apiRequest(`${item(REFLECTIONS_PATH, id)}/${action}`, memoryReflectionSchema, {
    method: "POST",
    ...(action === "revoke" ? {} : { body: { note } }),
  });
}
