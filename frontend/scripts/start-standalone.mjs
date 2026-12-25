/**
 * 在本機以 production 模式啟動 `pnpm build` 產生的 standalone 伺服器（`pnpm start`）。
 *
 * - 有 .env.local 就讀進來，與 `pnpm dev` 使用同一份設定；shell 裡已經設定的變數優先。
 * - 只監聽 127.0.0.1。這個伺服器會替寫入請求加上管理金鑰，本機執行時不應該開放給區域網路。
 *   要對外提供服務請使用 Docker 映像檔，或直接執行
 *   `HOSTNAME=0.0.0.0 node .next/standalone/server.js`，並在前面加上使用者驗證。
 */
import { existsSync } from "node:fs";
import { fileURLToPath, pathToFileURL } from "node:url";

const LOOPBACK_HOST = "127.0.0.1";

const projectRoot = fileURLToPath(new URL("..", import.meta.url));
const envFile = `${projectRoot}.env.local`;
const serverEntry = `${projectRoot}.next/standalone/server.js`;

if (!existsSync(serverEntry)) {
  throw new Error(`找不到 ${serverEntry}，請先執行 pnpm build。`);
}
if (existsSync(envFile)) {
  process.loadEnvFile(envFile);
}
process.env.HOSTNAME = LOOPBACK_HOST;

await import(pathToFileURL(serverEntry).href);
