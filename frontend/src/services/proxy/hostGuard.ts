/**
 * `Host` 標頭的允許清單（防 DNS rebinding）。
 *
 * 這個 proxy 只綁定在本機，而且會替寫入類請求附上管理金鑰。惡意網頁可以把自己的網域改解析到
 * 127.0.0.1，讓使用者的瀏覽器把它當成「同一個來源」——同源檢查擋不住它，因為對瀏覽器來說
 * 那真的是同一個來源。這種請求的 `Host` 是攻擊者的網域，不是 `localhost`：
 * 只處理 `Host` 在清單裡的請求，它就進不來（讀取與寫入都一樣）。
 *
 * 比對時不看連接埠與大小寫。`Host` 的格式不對（不是「主機名稱」或「主機名稱:連接埠」）一律不接受，
 * 不會從裡面挑出看起來像主機名稱的部分。清單裡有 `*` 代表不檢查，只應該用在前面另有反向代理把關的部署。
 */

export const ANY_HOST = "*";

/** 主機名稱（或方括號裡的 IPv6 位址），後面可以有連接埠。 */
const HOST_PATTERN = /^([a-z0-9.-]+|\[[0-9a-f:.]+\])(?::\d{1,5})?$/;

/** `Host` 標頭裡的主機名稱：去掉連接埠、轉成小寫，IPv6 位址保留方括號。格式不對時是 null。 */
export function readHostname(value: string): string | null {
  const match = HOST_PATTERN.exec(value.trim().toLowerCase());
  return match === null ? null : match[1];
}

/** 這個請求的 `Host` 在不在允許清單裡。沒有 `Host` 的請求不接受。 */
export function isAllowedHost(headers: Headers, allowedHosts: readonly string[]): boolean {
  if (allowedHosts.includes(ANY_HOST)) {
    return true;
  }
  const host = headers.get("host");
  const hostname = host === null ? null : readHostname(host);
  return hostname !== null && allowedHosts.includes(hostname);
}
