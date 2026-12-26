import { describe, expect, test } from "vitest";

import { BACKEND_UNREACHABLE, HEALTH_REPORT, LAST_SUCCESS_AT } from "@/test/fixtures";

import {
  ANALYSIS_RUN_STATUS_PRESENTATION,
  BACKTEST_JOB_STATUS_PRESENTATION,
  COMPONENT_STATUS_PRESENTATION,
  DATASET_STATUS_PRESENTATION,
  MODULE_STATUS_PRESENTATION,
  QUALITY_STATUS_PRESENTATION,
  resolveSystemStatus,
  SYNC_JOB_STATUS_PRESENTATION,
  SYSTEM_STATUS_PRESENTATION,
  TRAINING_JOB_STATUS_PRESENTATION,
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

describe("market status presentation", () => {
  test("keeps green and red for quality results that pass or fail", () => {
    expect(QUALITY_STATUS_PRESENTATION.pass).toEqual({ label: "通過", tone: "positive" });
    expect(QUALITY_STATUS_PRESENTATION.warn).toEqual({ label: "警告", tone: "warning" });
    expect(QUALITY_STATUS_PRESENTATION.fail).toEqual({ label: "失敗", tone: "negative" });
  });

  test("does not colour a sync job green or red before it has a result", () => {
    expect(SYNC_JOB_STATUS_PRESENTATION.pending).toEqual({ label: "等待中", tone: "muted" });
    expect(SYNC_JOB_STATUS_PRESENTATION.running).toEqual({ label: "執行中", tone: "warning" });
    expect(SYNC_JOB_STATUS_PRESENTATION.succeeded).toEqual({ label: "完成", tone: "positive" });
    expect(SYNC_JOB_STATUS_PRESENTATION.failed).toEqual({ label: "失敗", tone: "negative" });
  });

  test("presents dataset builds the same way as the other background jobs", () => {
    expect(DATASET_STATUS_PRESENTATION).toEqual(SYNC_JOB_STATUS_PRESENTATION);
  });

  test("presents training jobs the same way as the other background jobs", () => {
    expect(TRAINING_JOB_STATUS_PRESENTATION).toEqual(SYNC_JOB_STATUS_PRESENTATION);
  });

  test("presents backtests the same way as the other background jobs", () => {
    expect(BACKTEST_JOB_STATUS_PRESENTATION).toEqual(SYNC_JOB_STATUS_PRESENTATION);
  });

  test("presents analysis runs the same way as the other background jobs", () => {
    expect(ANALYSIS_RUN_STATUS_PRESENTATION.pending).toEqual({ label: "等待中", tone: "muted" });
    expect(ANALYSIS_RUN_STATUS_PRESENTATION.running).toEqual({ label: "執行中", tone: "warning" });
    expect(ANALYSIS_RUN_STATUS_PRESENTATION.succeeded).toEqual({ label: "完成", tone: "positive" });
    expect(ANALYSIS_RUN_STATUS_PRESENTATION.failed).toEqual({ label: "失敗", tone: "negative" });
  });
});
