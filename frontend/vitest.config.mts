import { fileURLToPath } from "node:url";
import { defineConfig } from "vitest/config";

function fromRoot(relativePath: string): string {
  return fileURLToPath(new URL(relativePath, import.meta.url));
}

export default defineConfig({
  resolve: {
    alias: {
      // 與 tsconfig.json 的 "@/*" 路徑別名保持一致。
      "@": fromRoot("./src"),
      // `server-only` 由 Next.js 的 bundler 處理；測試環境改用 Next.js 內附的空模組。
      "server-only": fromRoot("./node_modules/next/dist/compiled/server-only/empty.js"),
    },
  },
  test: {
    // 純邏輯與 proxy 的測試在 Node 環境執行（使用 Node 原生的 fetch / Request / Response）。
    // 元件測試在檔案開頭用 `// @vitest-environment happy-dom` 切換成有 DOM 的環境。
    environment: "node",
    include: ["src/**/*.test.{ts,tsx}"],
    setupFiles: ["./src/test/setup.ts"],
    coverage: {
      provider: "v8",
      include: ["src/**/*.{ts,tsx}"],
      exclude: ["src/**/*.test.{ts,tsx}", "src/test/**"],
      reporter: ["text-summary", "text"],
    },
  },
});
