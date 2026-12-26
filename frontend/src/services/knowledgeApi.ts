import { z } from "zod";

import {
  knowledgeHitSchema,
  knowledgeSourceDetailSchema,
  knowledgeSourceSchema,
  type KnowledgeHit,
  type KnowledgeSource,
  type KnowledgeSourceDetail,
  type KnowledgeSourceRequest,
} from "@/types/knowledge";

import { apiRequest } from "./apiClient";

const KNOWLEDGE_PATH = "/api/v1/knowledge";
const SOURCES_PATH = `${KNOWLEDGE_PATH}/sources`;

function sourcePath(id: string): string {
  return `${SOURCES_PATH}/${encodeURIComponent(id)}`;
}

export function getKnowledgeSources(signal?: AbortSignal): Promise<KnowledgeSource[]> {
  return apiRequest(SOURCES_PATH, z.array(knowledgeSourceSchema), { signal });
}

/** 一份來源與它的所有段落。 */
export function getKnowledgeSource(
  id: string,
  signal?: AbortSignal,
): Promise<KnowledgeSourceDetail> {
  return apiRequest(sourcePath(id), knowledgeSourceDetailSchema, { signal });
}

/** 匯入一份 Markdown；匯入之後要核准才會被檢索。 */
export function createKnowledgeSource(request: KnowledgeSourceRequest): Promise<KnowledgeSource> {
  return apiRequest(SOURCES_PATH, knowledgeSourceSchema, { method: "POST", body: request });
}

export function approveKnowledgeSource(id: string): Promise<KnowledgeSource> {
  return apiRequest(`${sourcePath(id)}/approve`, knowledgeSourceSchema, { method: "POST" });
}

/** 撤回之後不再被檢索，也不能再核准；紀錄保留。 */
export function revokeKnowledgeSource(id: string): Promise<KnowledgeSource> {
  return apiRequest(`${sourcePath(id)}/revoke`, knowledgeSourceSchema, { method: "POST" });
}

/** 檢索，與 Agent 使用的索引相同。 */
export function searchKnowledge(query: string, signal?: AbortSignal): Promise<KnowledgeHit[]> {
  const params = new URLSearchParams({ q: query });
  const path = `${KNOWLEDGE_PATH}/search?${params.toString()}`;
  return apiRequest(path, z.array(knowledgeHitSchema), { signal });
}
