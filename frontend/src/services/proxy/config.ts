// 這個模組會讀取管理金鑰，只能在伺服器端使用；被 Client Component 匯入時 build 會直接失敗。
import "server-only";

import { readHostname } from "./hostGuard";

/** Proxy 的執行期設定。 */

export const DEFAULT_BACKEND_INTERNAL_URL = "http://localhost:8000";

/** 等待後端開始回應的上限，超過就回 504，避免輪詢請求無限期堆積。開始回應之後的內容傳輸不計時。 */
export const UPSTREAM_TIMEOUT_MS = 30_000;

/** 沒有設定 `FRONTEND_ALLOWED_HOSTS` 時接受的 `Host`：只有本機。 */
export const DEFAULT_ALLOWED_HOSTS: readonly string[] = ["localhost", "127.0.0.1"];

export interface ProxyConfig {
  backendBaseUrl: string;
  adminApiKey: string | null;
  /** 接受哪些 `Host`（主機名稱，不含連接埠、小寫）；見 `hostGuard.ts`。 */
  allowedHosts: readonly string[];
}

type EnvSource = Readonly<Record<string, string | undefined>>;

/**
 * 從環境變數讀取設定。每次請求都呼叫一次，
 * 確保取得的是容器啟動時注入的值，而不是 build 階段的值。
 */
export function readProxyConfig(env: EnvSource): ProxyConfig {
  return {
    backendBaseUrl: env.BACKEND_INTERNAL_URL?.trim() || DEFAULT_BACKEND_INTERNAL_URL,
    adminApiKey: env.ADMIN_API_KEY?.trim() || null,
    allowedHosts: readAllowedHosts(env.FRONTEND_ALLOWED_HOSTS),
  };
}

/**
 * 逗號分隔的主機名稱；沒有設定或全是空白時只接受本機。
 * 寫了連接埠（`myhost:3000`）的項目只留主機名稱，否則它永遠比對不到；
 * 讀不出主機名稱的項目（包含 `*`）原樣保留。
 */
function readAllowedHosts(value: string | undefined): readonly string[] {
  const hosts = (value ?? "")
    .split(",")
    .map((host) => host.trim().toLowerCase())
    .filter((host) => host !== "")
    .map((host) => readHostname(host) ?? host);
  return hosts.length === 0 ? DEFAULT_ALLOWED_HOSTS : hosts;
}
