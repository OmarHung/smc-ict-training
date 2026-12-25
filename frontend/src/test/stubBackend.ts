import { vi, type Mock } from "vitest";

import { buildErrorEnvelope, PROXY_ERRORS } from "@/services/proxy/proxyError";

/** 測試用的回應：HTTP 狀態碼加上 JSON body。 */
export interface StubResponse {
  status: number;
  body: unknown;
}

export const HEALTH_PATH = "/api/v1/health";
export const SYSTEM_INFO_PATH = "/api/v1/system/info";

/** 後端正常回應時的 envelope。 */
export function successResponse(data: unknown, status = 200): StubResponse {
  return { status, body: { success: true, data, error: null, meta: null } };
}

/** 後端沒有啟動時，proxy 實際會回給瀏覽器的內容（與正式程式共用同一份定義）。 */
export const BACKEND_UNREACHABLE_RESPONSE: StubResponse = {
  status: PROXY_ERRORS.BACKEND_UNREACHABLE.status,
  body: buildErrorEnvelope("BACKEND_UNREACHABLE"),
};

type FetchMock = Mock<(input: string, init?: RequestInit) => Promise<Response>>;

/**
 * 把全域的 fetch 換成依路徑回應的替身。
 * `routes` 的值可以在測試中途改掉，用來模擬後端從離線恢復。
 * 用完要呼叫 `vi.unstubAllGlobals()` 還原。
 */
export function stubBackend(routes: Record<string, StubResponse>): FetchMock {
  const fetchMock: FetchMock = vi.fn(async (input) => {
    const route = routes[input];
    if (route === undefined) {
      throw new Error(`測試沒有定義 ${input} 的回應`);
    }
    return Response.json(route.body, { status: route.status });
  });
  vi.stubGlobal("fetch", fetchMock);

  return fetchMock;
}

/** 某個路徑被請求的次數。 */
export function countRequests(fetchMock: FetchMock, path: string): number {
  return fetchMock.mock.calls.filter(([input]) => input === path).length;
}
