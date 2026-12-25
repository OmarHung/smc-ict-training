import { afterEach, describe, expect, test, vi } from "vitest";

import { ApiError } from "./apiError";
import { getHealth, getSystemInfo } from "./systemApi";

/** API 契約文件裡的範例回應，只作為測試資料使用。 */
const HEALTH_DATA = {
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

const SYSTEM_INFO_DATA = {
  app_name: "SMC / ICT AI Trading Research Platform",
  version: "0.1.0",
  environment: "development",
  live_trading_enabled: false,
  default_exchange: "okx",
  default_symbols: ["BTC-USDT-SWAP", "ETH-USDT-SWAP"],
  default_timeframes: ["1m", "5m", "15m", "1H", "4H", "1D"],
  modules: [
    { key: "foundation", name: "Project Foundation", phase: 1, status: "available" },
    { key: "market_data", name: "Market Data Engine", phase: 2, status: "planned" },
  ],
};

function stubGlobalFetch(data: unknown, status = 200) {
  const fetchMock = vi.fn(async (input: string, init?: RequestInit) => {
    void input;
    void init;
    return Response.json({ success: true, data, error: null, meta: null }, { status });
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("getHealth", () => {
  test("requests the health endpoint through the same-origin proxy", async () => {
    const fetchMock = stubGlobalFetch(HEALTH_DATA);

    const report = await getHealth();

    expect(fetchMock.mock.calls[0][0]).toBe("/api/v1/health");
    expect(report).toEqual(HEALTH_DATA);
  });

  test("returns the report of a down system delivered with http 503", async () => {
    stubGlobalFetch({ ...HEALTH_DATA, status: "down" }, 503);

    const report = await getHealth();

    expect(report.status).toBe("down");
  });

  test("accepts components the frontend has never seen before", async () => {
    const components = {
      ...HEALTH_DATA.components,
      exchange_feed: { status: "ok", detail: "connected", latency_ms: 35 },
    };
    stubGlobalFetch({ ...HEALTH_DATA, components });

    const report = await getHealth();

    expect(Object.keys(report.components)).toContain("exchange_feed");
  });

  test.each([
    ["an unknown overall status", { ...HEALTH_DATA, status: "starting" }],
    [
      "an unknown component status",
      { ...HEALTH_DATA, components: { redis: { status: "degraded", detail: "", latency_ms: 1 } } },
    ],
    ["a missing components map", { ...HEALTH_DATA, components: undefined }],
  ])("rejects a report with %s", async (_label, data) => {
    stubGlobalFetch(data);

    const request = getHealth();

    await expect(request).rejects.toBeInstanceOf(ApiError);
    await expect(request).rejects.toMatchObject({ code: "INVALID_RESPONSE" });
  });
});

describe("getSystemInfo", () => {
  test("requests the system info endpoint through the same-origin proxy", async () => {
    const fetchMock = stubGlobalFetch(SYSTEM_INFO_DATA);

    const info = await getSystemInfo();

    expect(fetchMock.mock.calls[0][0]).toBe("/api/v1/system/info");
    expect(info).toEqual(SYSTEM_INFO_DATA);
  });

  test.each([
    ["a non-boolean live trading flag", { ...SYSTEM_INFO_DATA, live_trading_enabled: "false" }],
    [
      "an unknown module status",
      { ...SYSTEM_INFO_DATA, modules: [{ key: "x", name: "X", phase: 9, status: "beta" }] },
    ],
    ["a missing module list", { ...SYSTEM_INFO_DATA, modules: undefined }],
  ])("rejects system info with %s", async (_label, data) => {
    stubGlobalFetch(data);

    await expect(getSystemInfo()).rejects.toMatchObject({ code: "INVALID_RESPONSE" });
  });
});
