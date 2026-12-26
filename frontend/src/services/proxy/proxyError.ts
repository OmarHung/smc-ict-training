import type { ApiEnvelope } from "@/types/api";

/** Proxy 自己產生的錯誤。格式與後端相同，前端只需要一種解析方式。 */
export const PROXY_ERRORS = {
  BACKEND_UNREACHABLE: {
    status: 502,
    message: "無法連線到後端 API 服務，請確認後端是否已啟動。",
  },
  BACKEND_TIMEOUT: {
    status: 504,
    message: "後端 API 回應逾時。",
  },
  BACKEND_REDIRECT_BLOCKED: {
    status: 502,
    message: "後端回應了重新導向，Proxy 不會跟隨。",
  },
  INVALID_PATH: {
    status: 400,
    message: "無效的 API 路徑。",
  },
  PROXY_MISCONFIGURED: {
    status: 500,
    message: "前端伺服器的 BACKEND_INTERNAL_URL 設定無效。",
  },
  INVALID_HOST: {
    status: 400,
    message: "不接受這個 Host 的請求。",
  },
  CROSS_SITE_REQUEST_BLOCKED: {
    status: 403,
    message: "已拒絕來自其他網站的寫入請求。",
  },
} as const;

export type ProxyErrorCode = keyof typeof PROXY_ERRORS;

export function buildErrorEnvelope(code: ProxyErrorCode, details?: unknown): ApiEnvelope<never> {
  const error =
    details === undefined
      ? { code, message: PROXY_ERRORS[code].message }
      : { code, message: PROXY_ERRORS[code].message, details };
  return { success: false, data: null, error, meta: null };
}

export function proxyErrorResponse(code: ProxyErrorCode, details?: unknown): Response {
  return Response.json(buildErrorEnvelope(code, details), {
    status: PROXY_ERRORS[code].status,
    headers: { "cache-control": "no-store" },
  });
}
