import { readProxyConfig } from "@/services/proxy/config";
import { forwardToBackend } from "@/services/proxy/forward";

/**
 * 後端 API 的 server-side proxy：`/api/v1/*` → `${BACKEND_INTERNAL_URL}/api/v1/*`。
 *
 * 瀏覽器只會連到這裡，不會直接連後端，也拿不到 `ADMIN_API_KEY`。
 * 環境變數在每次請求時讀取，因此同一個映像檔可以用不同的執行期設定啟動。
 */
function handleRequest(request: Request): Promise<Response> {
  return forwardToBackend(request, readProxyConfig(process.env));
}

export {
  handleRequest as GET,
  handleRequest as POST,
  handleRequest as PUT,
  handleRequest as PATCH,
  handleRequest as DELETE,
};
