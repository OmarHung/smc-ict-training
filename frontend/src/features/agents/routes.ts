/** LLM 功能各頁的路徑，連結一律從這裡組。 */
export const OBSERVATIONS_HREF = "/agents/observations";
export const REVIEWS_HREF = "/agents/reviews";
export const EVALUATIONS_HREF = "/agents/evaluations";
export const KNOWLEDGE_HREF = "/knowledge";
export const MEMORY_HREF = "/memory";

function child(base: string, id: string): string {
  return `${base}/${encodeURIComponent(id)}`;
}

export const observationHref = (id: string) => child(OBSERVATIONS_HREF, id);
export const observationStartHref = (accountId: string) =>
  `${OBSERVATIONS_HREF}?account=${encodeURIComponent(accountId)}#start-observation`;
export const reviewHref = (id: string) => child(REVIEWS_HREF, id);
export const evaluationHref = (id: string) => child(EVALUATIONS_HREF, id);
export const agentRunHref = (id: string) => child("/agents/runs", id);
export const knowledgeHref = (id: string) => child(KNOWLEDGE_HREF, id);
export const episodeHref = (id: string) => child(MEMORY_HREF, id);
