import { describe, expect, test } from "vitest";

import { HEALTH_POLL_INTERVAL_MS } from "./useHealth";
import {
  getSystemInfoRefetchInterval,
  SYSTEM_INFO_REFRESH_INTERVAL_MS,
  SYSTEM_INFO_RETRY_INTERVAL_MS,
} from "./useSystemInfo";

describe("polling intervals", () => {
  test("polls health every 10 seconds", () => {
    expect(HEALTH_POLL_INTERVAL_MS).toBe(10_000);
  });

  test("refreshes system info once a minute while requests succeed", () => {
    expect(getSystemInfoRefetchInterval(false)).toBe(SYSTEM_INFO_REFRESH_INTERVAL_MS);
    expect(SYSTEM_INFO_REFRESH_INTERVAL_MS).toBe(60_000);
  });

  test("retries system info sooner after a failure so the screen recovers by itself", () => {
    expect(getSystemInfoRefetchInterval(true)).toBe(SYSTEM_INFO_RETRY_INTERVAL_MS);
    expect(SYSTEM_INFO_RETRY_INTERVAL_MS).toBeLessThan(SYSTEM_INFO_REFRESH_INTERVAL_MS);
  });
});
