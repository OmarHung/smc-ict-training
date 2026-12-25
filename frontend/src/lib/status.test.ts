import { describe, expect, test } from "vitest";

import { BACKEND_UNREACHABLE, HEALTH_REPORT, LAST_SUCCESS_AT } from "@/test/fixtures";

import {
  COMPONENT_STATUS_PRESENTATION,
  MODULE_STATUS_PRESENTATION,
  resolveSystemStatus,
  SYSTEM_STATUS_PRESENTATION,
} from "./status";

describe("resolveSystemStatus", () => {
  test("is checking while the first health request is in flight", () => {
    expect(resolveSystemStatus({ kind: "loading" })).toBe("checking");
  });

  test.each(["ok", "degraded", "down"] as const)(
    "passes through the %s status reported by the backend",
    (status) => {
      const data = { ...HEALTH_REPORT, status };

      expect(resolveSystemStatus({ kind: "ready", data, refreshError: null })).toBe(status);
    },
  );

  test("is offline when the backend cannot be reached, even if it answered before", () => {
    const view = {
      kind: "error",
      error: BACKEND_UNREACHABLE,
      lastSuccessAt: LAST_SUCCESS_AT,
    } as const;

    expect(resolveSystemStatus(view)).toBe("offline");
  });
});

describe("status presentation", () => {
  test("reserves the positive tone for healthy states only", () => {
    const positiveLabels = [
      ...Object.values(SYSTEM_STATUS_PRESENTATION),
      ...Object.values(COMPONENT_STATUS_PRESENTATION),
      ...Object.values(MODULE_STATUS_PRESENTATION),
    ]
      .filter(({ tone }) => tone === "positive")
      .map(({ label }) => label);

    expect(new Set(positiveLabels)).toEqual(new Set(["正常"]));
  });

  test("shows down and offline with the negative tone", () => {
    expect(SYSTEM_STATUS_PRESENTATION.down.tone).toBe("negative");
    expect(SYSTEM_STATUS_PRESENTATION.offline.tone).toBe("negative");
    expect(COMPONENT_STATUS_PRESENTATION.down.tone).toBe("negative");
  });

  test("does not use health colours for module progress", () => {
    const tones = Object.values(MODULE_STATUS_PRESENTATION).map(({ tone }) => tone);

    expect(tones).not.toContain("positive");
    expect(tones).not.toContain("negative");
  });
});
