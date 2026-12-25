import { describe, expect, test } from "vitest";

import {
  getMarketRefetchInterval,
  MARKET_QUERY_KEYS,
  MARKET_REFRESH_INTERVAL_MS,
  MARKET_RETRY_INTERVAL_MS,
} from "./useMarketData";

describe("market list refresh interval", () => {
  test("refreshes once a minute while requests succeed", () => {
    expect(getMarketRefetchInterval(false)).toBe(MARKET_REFRESH_INTERVAL_MS);
    expect(MARKET_REFRESH_INTERVAL_MS).toBe(60_000);
  });

  test("never polls coverage faster than the 15 second cache on the backend", () => {
    const BACKEND_COVERAGE_CACHE_MS = 15_000;

    expect(MARKET_REFRESH_INTERVAL_MS).toBeGreaterThanOrEqual(BACKEND_COVERAGE_CACHE_MS);
  });

  test("retries sooner after a failure so the screen recovers by itself", () => {
    expect(getMarketRefetchInterval(true)).toBe(MARKET_RETRY_INTERVAL_MS);
    expect(MARKET_RETRY_INTERVAL_MS).toBeLessThan(MARKET_REFRESH_INTERVAL_MS);
  });
});

describe("MARKET_QUERY_KEYS", () => {
  test("gives every list its own cache entry", () => {
    const keys = Object.values(MARKET_QUERY_KEYS).map((key) => key.join("/"));

    expect(new Set(keys).size).toBe(keys.length);
  });
});
