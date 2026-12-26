// 這個模組會讀取管理金鑰，只能在伺服器端使用；被 Client Component 匯入時 build 會直接失敗。
import "server-only";

/** Proxy 的執行期設定。 */

export const DEFAULT_BACKEND_INTERNAL_URL = "http://localhost:8000";

/** 等待後端開始回應的上限，超過就回 504，避免輪詢請求無限期堆積。開始回應之後的內容傳輸不計時。 */
export const UPSTREAM_TIMEOUT_MS = 30_000;

export interface ProxyConfig {
  backendBaseUrl: string;
  adminApiKey: string | null;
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
  };
}
