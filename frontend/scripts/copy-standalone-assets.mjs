/**
 * `next build`（output: "standalone"）產生的 .next/standalone 不包含靜態檔，
 * 這支腳本在 build 之後把它們複製進去，讓 standalone 目錄可以獨立執行：
 *
 *   .next/static  →  .next/standalone/.next/static
 *   public        →  .next/standalone/public
 *
 * 本機的 `pnpm start` 與 Docker 映像檔都直接使用這個目錄。
 */
import { cpSync, existsSync } from "node:fs";
import { fileURLToPath } from "node:url";

const projectRoot = fileURLToPath(new URL("..", import.meta.url));
const standaloneDir = `${projectRoot}.next/standalone`;

/** 來源（相對於專案根目錄）與 standalone 目錄內的目的地。 */
const ASSET_DIRECTORIES = [
  { from: ".next/static", to: ".next/static", isRequired: true },
  { from: "public", to: "public", isRequired: false },
];

if (!existsSync(standaloneDir)) {
  throw new Error(
    `找不到 ${standaloneDir}。請確認 next.config.ts 設定了 output: "standalone"，而且 next build 已經成功。`,
  );
}

for (const { from, to, isRequired } of ASSET_DIRECTORIES) {
  const source = `${projectRoot}${from}`;
  if (!existsSync(source)) {
    if (isRequired) {
      throw new Error(`找不到 ${source}，無法完成 standalone 輸出。`);
    }
    continue;
  }
  cpSync(source, `${standaloneDir}/${to}`, { recursive: true });
}
