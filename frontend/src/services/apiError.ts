/** 前端自己產生的錯誤代碼（後端與 proxy 的代碼會原樣保留）。 */
export const CLIENT_ERROR_CODES = {
  /** 請求沒有送達前端伺服器（斷線、伺服器沒啟動）。 */
  NETWORK_ERROR: "NETWORK_ERROR",
  /** 回應不是合法的 JSON、不是 envelope，或資料不符合契約。 */
  INVALID_RESPONSE: "INVALID_RESPONSE",
  /** 沒有對應代碼的非預期錯誤。 */
  UNKNOWN_ERROR: "UNKNOWN_ERROR",
} as const;

/** 沒有收到 HTTP 回應時使用的狀態值。 */
export const NO_HTTP_STATUS = 0;

/** 後端表示「要找的東西不存在」時使用的代碼與 HTTP 狀態。 */
const NOT_FOUND_CODE = "NOT_FOUND";
const NOT_FOUND_STATUS = 404;

interface ApiErrorInit {
  code: string;
  message: string;
  status: number;
  details?: unknown;
  cause?: unknown;
}

/** API 呼叫失敗的統一錯誤型別：UI 只需要處理這一種。 */
export class ApiError extends Error {
  readonly code: string;
  readonly status: number;
  readonly details: unknown;

  constructor({ code, message, status, details, cause }: ApiErrorInit) {
    super(message, { cause });
    this.name = "ApiError";
    this.code = code;
    this.status = status;
    this.details = details;
  }
}

/** 把任何被丟出的值轉成 ApiError，讓畫面一定有代碼與訊息可以顯示。 */
export function toApiError(error: unknown): ApiError {
  if (error instanceof ApiError) {
    return error;
  }
  return new ApiError({
    code: CLIENT_ERROR_CODES.UNKNOWN_ERROR,
    message: error instanceof Error && error.message ? error.message : "發生未預期的錯誤。",
    status: NO_HTTP_STATUS,
    cause: error,
  });
}

/**
 * 後端明確表示要找的東西不存在（例如這個標的 × 時間框架還沒有完成的分析）。
 * 這不是故障：畫面應該顯示「還沒有」的空狀態，而不是錯誤狀態。
 */
export function isNotFoundError(error: ApiError): boolean {
  return error.code === NOT_FOUND_CODE && error.status === NOT_FOUND_STATUS;
}
