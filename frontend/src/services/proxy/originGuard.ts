/**
 * 寫入類請求的同源檢查（CSRF 防護）。
 *
 * Proxy 會替寫入類請求附上管理金鑰，所以如果其他網站能讓使用者的瀏覽器
 * 對這個 proxy 發出 POST，等於借用了管理權限。這裡依瀏覽器自動附上、
 * 網頁無法偽造的標頭判斷請求是否來自本站。
 */

const SAME_ORIGIN = "same-origin";

function isSameHost(origin: string, host: string | null): boolean {
  try {
    return host !== null && new URL(origin).host === host;
  } catch {
    // 例如沙箱 iframe 送出的 `Origin: null`。
    return false;
  }
}

/**
 * 判斷請求是否由其他網站發起。
 * 沒有 `Sec-Fetch-Site` 也沒有 `Origin` 的請求來自非瀏覽器用戶端（curl、腳本），
 * 不屬於 CSRF 的攻擊面，因此放行。
 */
export function isCrossSiteRequest(headers: Headers): boolean {
  const fetchSite = headers.get("sec-fetch-site");
  if (fetchSite !== null) {
    return fetchSite !== SAME_ORIGIN;
  }
  const origin = headers.get("origin");
  if (origin === null) {
    return false;
  }
  return !isSameHost(origin, headers.get("host"));
}
