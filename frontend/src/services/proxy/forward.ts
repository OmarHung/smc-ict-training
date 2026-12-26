import "server-only";

import { UPSTREAM_TIMEOUT_MS, type ProxyConfig } from "./config";
import { buildDownstreamHeaders, buildUpstreamHeaders, isSafeMethod } from "./headers";
import { isAllowedHost } from "./hostGuard";
import { isCrossSiteRequest } from "./originGuard";
import { proxyErrorResponse } from "./proxyError";
import { buildUpstreamUrl } from "./target";

export type FetchLike = (input: URL, init: RequestInit) => Promise<Response>;

/** 這些狀態碼的回應不可以帶 body。 */
const NULL_BODY_STATUSES: ReadonlySet<number> = new Set([204, 205, 304]);

/** 逾時的時候丟出的錯誤名稱（和 `AbortSignal.timeout()` 用的一樣）。 */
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
  // 先看 Host（讀取與寫入都檢查）：被改解析到本機的網域在瀏覽器眼中是同源，同源檢查擋不住。
  if (!isAllowedHost(request.headers, config.allowedHosts)) {
    return proxyErrorResponse("INVALID_HOST");
  }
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

  // 時間上限只算到後端開始回應（標頭回來）為止。內容可能是一個要傳一陣子的檔案，
  // 傳到一半不可以因為「等太久」被切斷；`AbortSignal.timeout()` 會連內容一起算，所以不用它。
  const waiting = new AbortController();
  const timer = setTimeout(
    () => waiting.abort(new DOMException("The operation timed out", TIMEOUT_ERROR_NAME)),
    UPSTREAM_TIMEOUT_MS,
  );
  let upstream: Response;
  try {
    upstream = await fetchImpl(target.url, {
      method,
      headers: buildUpstreamHeaders(method, request.headers, config.adminApiKey),
      body: await readRequestBody(request, method),
      // 不跟隨重新導向，避免管理金鑰被帶到其他主機。
      redirect: "manual",
      cache: "no-store",
      signal: waiting.signal,
    });
  } catch (error) {
    return toUnreachableResponse(error);
  } finally {
    clearTimeout(timer);
  }

  if (isRedirectStatus(upstream.status)) {
    return proxyErrorResponse("BACKEND_REDIRECT_BLOCKED");
  }
  return new Response(NULL_BODY_STATUSES.has(upstream.status) ? null : upstream.body, {
    status: upstream.status,
    headers: buildDownstreamHeaders(upstream.headers),
  });
}
