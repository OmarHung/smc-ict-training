import { describe, expect, test } from "vitest";

import type { ResourceView } from "@/lib/resourceView";
import { BACKEND_UNREACHABLE, HEALTH_REPORT, SYSTEM_INFO } from "@/test/fixtures";
import type { HealthReport, SystemInfo } from "@/types/system";

import { resolveBuildInfo } from "./buildInfo";

const OFFLINE = { kind: "error", error: BACKEND_UNREACHABLE, lastSuccessAt: null } as const;

function readyHealth(overrides: Partial<HealthReport> = {}): ResourceView<HealthReport> {
  return { kind: "ready", data: { ...HEALTH_REPORT, ...overrides }, refreshError: null };
}

function readySystemInfo(overrides: Partial<SystemInfo> = {}): ResourceView<SystemInfo> {
  return { kind: "ready", data: { ...SYSTEM_INFO, ...overrides }, refreshError: null };
}

describe("resolveBuildInfo", () => {
  test("prefers the values from system info", () => {
    const systemInfo = readySystemInfo({ environment: "production", version: "1.4.0" });
    const health = readyHealth({ environment: "development", version: "0.1.0" });

    expect(resolveBuildInfo(systemInfo, health)).toEqual({
      environment: "production",
      version: "1.4.0",
    });
  });

  test("falls back to health when system info is unavailable", () => {
    const health = readyHealth({ environment: "staging", version: "0.9.2" });

    expect(resolveBuildInfo(OFFLINE, health)).toEqual({ environment: "staging", version: "0.9.2" });
  });

  test.each([
    ["both are loading", { kind: "loading" } as const, { kind: "loading" } as const],
    ["both failed", OFFLINE, OFFLINE],
  ])("is unknown when %s", (_label, systemInfo, health) => {
    expect(resolveBuildInfo(systemInfo, health)).toEqual({ environment: null, version: null });
  });
});
