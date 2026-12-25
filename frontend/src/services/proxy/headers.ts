/** Proxy 的標頭處理：全部採用允許清單，沒有列出的標頭一律不轉發。 */

export const ADMIN_API_KEY_HEADER = "X-API-Key";

/** 只有這些瀏覽器請求標頭會送到後端。Cookie、Host、Authorization、X-API-Key 都不在其中。 */
const FORWARDED_REQUEST_HEADERS = ["accept", "content-type"] as const;

/** 只有這些後端回應標頭會回傳給瀏覽器。 */
const FORWARDED_RESPONSE_HEADERS = [
  "content-type",
  "content-disposition",
  "cache-control",
  "retry-after",
] as const;

const SAFE_METHODS: ReadonlySet<string> = new Set(["GET", "HEAD"]);

const DEFAULT_CACHE_CONTROL = "no-store";

/** GET / HEAD 是唯讀請求，不需要管理金鑰。 */
export function isSafeMethod(method: string): boolean {
  return SAFE_METHODS.has(method.toUpperCase());
}

function copyAllowedHeaders(source: Headers, allowed: readonly string[]): Headers {
  const result = new Headers();
  for (const name of allowed) {
    const value = source.get(name);
    if (value !== null) {
      result.set(name, value);
    }
  }
  return result;
}

/**
 * 組出送往後端的標頭。
 * 寫入類請求（非 GET / HEAD）才會附上 server-side 的管理金鑰；
 * 瀏覽器自己帶來的 X-API-Key 永遠不會被採用。
 */
export function buildUpstreamHeaders(
  method: string,
  incoming: Headers,
  adminApiKey: string | null,
): Headers {
  const headers = copyAllowedHeaders(incoming, FORWARDED_REQUEST_HEADERS);
  if (!isSafeMethod(method) && adminApiKey) {
    headers.set(ADMIN_API_KEY_HEADER, adminApiKey);
  }
  return headers;
}

/** 組出回傳給瀏覽器的標頭。API 回應預設不讓瀏覽器快取。 */
export function buildDownstreamHeaders(upstream: Headers): Headers {
  const headers = copyAllowedHeaders(upstream, FORWARDED_RESPONSE_HEADERS);
  if (!headers.has("cache-control")) {
    headers.set("cache-control", DEFAULT_CACHE_CONTROL);
  }
  return headers;
}
