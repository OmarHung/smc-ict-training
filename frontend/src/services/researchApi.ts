import { z } from "zod";

import {
  experimentSchema,
  holdoutRunSchema,
  researchCatalogSchema,
  type Experiment,
  type ExperimentRequest,
  type HoldoutRun,
  type ResearchCatalog,
} from "@/types/research";

import { apiRequest } from "./apiClient";

const RESEARCH_PATH = "/api/v1/research";
const EXPERIMENTS_PATH = `${RESEARCH_PATH}/experiments`;
const HOLDOUT_PATH = `${RESEARCH_PATH}/holdout`;
/** 後端一次最多回傳的筆數。 */
const LIST_LIMIT = 200;

function item(id: string): string {
  return `${EXPERIMENTS_PATH}/${encodeURIComponent(id)}`;
}

/** 可以研究的型態、條件與檢驗標準。 */
export function getResearchCatalog(signal?: AbortSignal): Promise<ResearchCatalog> {
  return apiRequest(`${RESEARCH_PATH}/catalog`, researchCatalogSchema, { signal });
}

/** 所有實驗，包含沒有通過的；新的在前。 */
export function getExperiments(signal?: AbortSignal): Promise<Experiment[]> {
  const path = `${EXPERIMENTS_PATH}?limit=${LIST_LIMIT}`;
  return apiRequest(path, z.array(experimentSchema), { signal });
}

export function getExperiment(id: string, signal?: AbortSignal): Promise<Experiment> {
  return apiRequest(item(id), experimentSchema, { signal });
}

/** 登記實驗。登記之後不能修改。 */
export function createExperiment(request: ExperimentRequest): Promise<Experiment> {
  return apiRequest(EXPERIMENTS_PATH, experimentSchema, { method: "POST", body: request });
}

export function retryExperiment(id: string): Promise<Experiment> {
  return apiRequest(`${item(id)}/retry`, experimentSchema, { method: "POST" });
}

/** 封存資料的驗收；還沒有打開時是 null。 */
export function getHoldoutRun(signal?: AbortSignal): Promise<HoldoutRun | null> {
  return apiRequest(HOLDOUT_PATH, holdoutRunSchema.nullable(), { signal });
}

/** 打開封存資料。**只能做一次**；呼叫端要先請使用者確認。 */
export function openHoldout(experimentIds: readonly string[]): Promise<HoldoutRun> {
  return apiRequest(HOLDOUT_PATH, holdoutRunSchema, {
    method: "POST",
    body: { experiment_ids: experimentIds, confirm: true },
  });
}

export function retryHoldout(): Promise<HoldoutRun> {
  return apiRequest(`${HOLDOUT_PATH}/retry`, holdoutRunSchema, { method: "POST" });
}
