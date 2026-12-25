/** 把瀏覽器請求的路徑對應到後端 URL，並確保結果不會離開 `/api/v1/` 這個範圍。 */

export const API_PREFIX = "/api/v1/";

const ALLOWED_PROTOCOLS: ReadonlySet<string> = new Set(["http:", "https:"]);

/** 解碼後不可以出現的字元：路徑分隔符號與控制字元。 */
const FORBIDDEN_SEGMENT_PATTERN = /[/\\\u0000-\u001f\u007f]/;

export type UpstreamTarget =
  | { ok: true; url: URL }
  | { ok: false; code: "INVALID_PATH" | "INVALID_BACKEND_URL" };

function parseBackendBaseUrl(backendBaseUrl: string): URL | null {
  try {
    const url = new URL(backendBaseUrl);
    return ALLOWED_PROTOCOLS.has(url.protocol) ? url : null;
  } catch {
    return null;
  }
}

/**
 * 路徑片段解碼後如果是 `.`、`..`、空字串，或夾帶分隔符號，
 * URL 正規化之後就可能跳出 `/api/v1/`，因此一律拒絕。
 */
function isSafeSegment(segment: string): boolean {
  let decoded: string;
  try {
    decoded = decodeURIComponent(segment);
  } catch {
    return false;
  }
  if (decoded === "" || decoded === "." || decoded === "..") {
    return false;
  }
  return !FORBIDDEN_SEGMENT_PATTERN.test(decoded);
}

function isSafeApiPath(pathname: string): boolean {
  if (!pathname.startsWith(API_PREFIX)) {
    return false;
  }
  return pathname.slice(API_PREFIX.length).split("/").every(isSafeSegment);
}

/**
 * @param backendBaseUrl `BACKEND_INTERNAL_URL` 的值，例如 `http://backend:8000`
 * @param pathname 瀏覽器請求的路徑（維持原本的編碼），例如 `/api/v1/health`
 * @param search 含開頭 `?` 的 query string，沒有則為空字串
 */
export function buildUpstreamUrl(
  backendBaseUrl: string,
  pathname: string,
  search: string,
): UpstreamTarget {
  const base = parseBackendBaseUrl(backendBaseUrl);
  if (!base) {
    return { ok: false, code: "INVALID_BACKEND_URL" };
  }
  if (!isSafeApiPath(pathname)) {
    return { ok: false, code: "INVALID_PATH" };
  }

  const basePath = base.pathname.replace(/\/+$/, "");
  const expectedPath = `${basePath}${pathname}`;
  const url = new URL(`${base.origin}${expectedPath}${search}`);

  // 最後一道確認：正規化之後仍然是同一個後端、同一條路徑。
  if (url.origin !== base.origin || url.pathname !== expectedPath) {
    return { ok: false, code: "INVALID_PATH" };
  }
  return { ok: true, url };
}
