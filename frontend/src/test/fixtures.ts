import { ApiError } from "@/services/apiError";
import type { HealthReport, SystemInfo } from "@/types/system";

/**
 * 測試專用的資料，內容取自 API 契約文件的範例。
 * 只能被 *.test.ts(x) 匯入；畫面上的資料一律來自後端 API。
 */

export const HEALTH_REPORT: HealthReport = {
  status: "degraded",
  version: "0.1.0",
  environment: "development",
  timestamp: "2026-12-25T15:30:00Z",
  components: {
    database: { status: "ok", detail: "PostgreSQL 16.4", latency_ms: 1.2 },
    migrations: { status: "ok", detail: "revision 0001 (head)", latency_ms: null },
    redis: { status: "ok", detail: "PONG", latency_ms: 0.4 },
    worker: { status: "down", detail: "沒有 Celery worker 回應", latency_ms: null },
  },
};

export const SYSTEM_INFO: SystemInfo = {
  app_name: "SMC / ICT AI Trading Research Platform",
  version: "0.1.0",
  environment: "development",
  live_trading_enabled: false,
  default_exchange: "okx",
  default_symbols: ["BTC-USDT-SWAP", "ETH-USDT-SWAP"],
  default_timeframes: ["1m", "5m", "15m", "1H", "4H", "1D"],
  modules: [
    { key: "market_data", name: "Market Data Engine", phase: 2, status: "planned" },
    { key: "foundation", name: "Project Foundation", phase: 1, status: "available" },
    { key: "smc_ict_rules", name: "SMC / ICT Rule Engine", phase: 3, status: "in_progress" },
  ],
};

export const BACKEND_UNREACHABLE = new ApiError({
  code: "BACKEND_UNREACHABLE",
  message: "無法連線到後端 API 服務，請確認後端是否已啟動。",
  status: 502,
});

/** 2026-12-25 15:29:50 UTC */
export const LAST_SUCCESS_AT = Date.UTC(2026, 11, 25, 15, 29, 50);
