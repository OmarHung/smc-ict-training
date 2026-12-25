import "server-only";

import { UPSTREAM_TIMEOUT_MS, type ProxyConfig } from "./config";
import { buildDownstreamHeaders, buildUpstreamHeaders, isSafeMethod } from "./headers";
import { isCrossSiteRequest } from "./originGuard";
import { proxyErrorResponse } from "./proxyError";
import { buildUpstreamUrl } from "./target";

export type FetchLike = (input: URL, init: RequestInit) => Promise<Response>;

/** 這些狀態碼的回應不可以帶 body。 */
const NULL_BODY_STATUSES: ReadonlySet<number> = new Set([204, 205, 304]);

/** `AbortSignal.timeout()` 逾時的時候丟出的錯誤名稱。 */
const TIMEOUT_ERROR_NAME = "TimeoutError";

function isRedirectStatus(status: number): boolean {
  return status >= 300 && status < 400 && status !== 304;
}

function isTimeoutError(error: unknown): boolean {
  return error instanceof Error && error.name === TIMEOUT_ERROR_NAME;
}

/** 取出底層的網路錯誤代碼（例如 ECONNREFUSED、ENOTFOUND），方便判斷是哪一種連線問題。 */
function readCauseCode(error: unknown): string | undefined {
  if (!(error instanceof Error) || typeof error.cause !== "object" || error.cause === null) {
    return undefined;
  }
  const code = (error.cause as { code?: unknown }).code;
  return typeof code === "string" ? code : undefined;
}

async function readRequestBody(request: Request, method: string): Promise<ArrayBuffer | undefined> {
  if (isSafeMethod(method)) {
    return undefined;
  }
  const body = await request.arrayBuffer();
  return body.byteLength > 0 ? body : undefined;
}

function toUnreachableResponse(error: unknown): Response {
  if (isTimeoutError(error)) {
    return proxyErrorResponse("BACKEND_TIMEOUT");
  }
  const cause = readCauseCode(error);
  return proxyErrorResponse("BACKEND_UNREACHABLE", cause ? { cause } : undefined);
}

/**
 * 把一個 `/api/v1/*` 請求轉發到後端，並把後端的回應原樣（狀態碼與 body）帶回。
 * 後端位址與管理金鑰都只存在伺服器端，不會出現在回應裡。
 */
export async function forwardToBackend(
  request: Request,
  config: ProxyConfig,
  fetchImpl: FetchLike = fetch,
): Promise<Response> {
  const method = request.method.toUpperCase();
  if (!isSafeMethod(method) && isCrossSiteRequest(request.headers)) {
    return proxyErrorResponse("CROSS_SITE_REQUEST_BLOCKED");
  }

  const { pathname, search } = new URL(request.url);
  const target = buildUpstreamUrl(config.backendBaseUrl, pathname, search);
  if (!target.ok) {
    return proxyErrorResponse(
      target.code === "INVALID_PATH" ? "INVALID_PATH" : "PROXY_MISCONFIGURED",
    );
  }

  let upstream: Response;
  try {
    upstream = await fetchImpl(target.url, {
      method,
      headers: buildUpstreamHeaders(method, request.headers, config.adminApiKey),
      body: await readRequestBody(request, method),
      // 不跟隨重新導向，避免管理金鑰被帶到其他主機。
      redirect: "manual",
      cache: "no-store",
      signal: AbortSignal.timeout(UPSTREAM_TIMEOUT_MS),
    });
  } catch (error) {
    return toUnreachableResponse(error);
  }

  if (isRedirectStatus(upstream.status)) {
    return proxyErrorResponse("BACKEND_REDIRECT_BLOCKED");
  }
  return new Response(NULL_BODY_STATUSES.has(upstream.status) ? null : upstream.body, {
    status: upstream.status,
    headers: buildDownstreamHeaders(upstream.headers),
  });
}
