import { describe, expect, test } from "vitest";

import { BACKEND_UNREACHABLE, HEALTH_REPORT, LAST_SUCCESS_AT } from "@/test/fixtures";
import type { HealthReport } from "@/types/system";

import {
  describeOverview,
  listDownComponents,
  resolveFreshness,
  summarizeHealth,
} from "./healthSummary";

const ALL_OK: HealthReport = {
  ...HEALTH_REPORT,
  status: "ok",
  components: {
    database: { status: "ok", detail: "PostgreSQL 16.4", latency_ms: 1.2 },
    redis: { status: "ok", detail: "PONG", latency_ms: 0.4 },
  },
};

describe("listDownComponents", () => {
  test("lists the components that are down in the order reported", () => {
    const report: HealthReport = {
      ...HEALTH_REPORT,
      components: {
        redis: { status: "down", detail: "timeout", latency_ms: null },
        database: { status: "ok", detail: "PostgreSQL 16.4", latency_ms: 1.2 },
        worker: { status: "down", detail: "no response", latency_ms: null },
      },
    };

    expect(listDownComponents(report)).toEqual(["redis", "worker"]);
  });

  test("returns an empty list when every component is ok", () => {
    expect(listDownComponents(ALL_OK)).toEqual([]);
  });
});

describe("summarizeHealth", () => {
  test("reports the total when every component is ok", () => {
    expect(summarizeHealth(ALL_OK)).toBe("2 個元件全部正常。");
  });

  test("names the components that are down", () => {
    expect(summarizeHealth(HEALTH_REPORT)).toBe("4 個元件中有 1 個異常：worker。");
  });

  test("says so when the backend reports no components", () => {
    expect(summarizeHealth({ ...HEALTH_REPORT, components: {} })).toBe("後端沒有回報任何元件。");
  });
});

describe("describeOverview", () => {
  test("says the check is in progress while loading", () => {
    expect(describeOverview({ kind: "loading" })).toBe("正在檢查系統狀態…");
  });

  test("says the backend cannot be reached on error", () => {
    const view = { kind: "error", error: BACKEND_UNREACHABLE, lastSuccessAt: null } as const;

    expect(describeOverview(view)).toBe("目前連不上後端，無法確認各元件的狀態。");
  });

  test("summarises the report once it is available", () => {
    const view = { kind: "ready", data: HEALTH_REPORT, refreshError: null } as const;

    expect(describeOverview(view)).toBe("4 個元件中有 1 個異常：worker。");
  });
});

describe("resolveFreshness", () => {
  test("uses the check time reported by the backend", () => {
    const view = { kind: "ready", data: HEALTH_REPORT, refreshError: null } as const;

    expect(resolveFreshness(view)).toEqual({ label: "檢查時間", at: "2026-12-25T15:30:00Z" });
  });

  test("uses the last successful fetch when the backend is unreachable", () => {
    const view = {
      kind: "error",
      error: BACKEND_UNREACHABLE,
      lastSuccessAt: LAST_SUCCESS_AT,
    } as const;

    expect(resolveFreshness(view)).toEqual({ label: "上次成功", at: LAST_SUCCESS_AT });
  });

  test.each([
    ["loading", { kind: "loading" } as const],
    [
      "an error with no earlier success",
      { kind: "error", error: BACKEND_UNREACHABLE, lastSuccessAt: null } as const,
    ],
  ])("shows no time for %s", (_label, view) => {
    expect(resolveFreshness(view)).toBeNull();
  });
});
