import { describe, expect, test } from "vitest";

import {
  FAILED_RUN,
  GAPPY_RUN,
  PENDING_RUN,
  RUNNING_RUN,
  SUCCEEDED_RUN,
} from "@/test/analysisFixtures";
import { BACKEND_UNREACHABLE } from "@/test/fixtures";

import {
  canRetryRun,
  describeAnalysisRuns,
  hasFinishedSuccessfully,
  listResultCounts,
} from "./analysisRuns";

describe("canRetryRun", () => {
  test("offers a retry for a failed run", () => {
    expect(canRetryRun(FAILED_RUN)).toBe(true);
  });

  test.each([
    ["pending", PENDING_RUN],
    ["running", RUNNING_RUN],
    ["succeeded", SUCCEEDED_RUN],
  ])("offers no retry for a %s run", (_status, run) => {
    expect(canRetryRun(run)).toBe(false);
  });
});

describe("hasFinishedSuccessfully", () => {
  test("is true only for a run whose results exist", () => {
    expect(hasFinishedSuccessfully(SUCCEEDED_RUN)).toBe(true);
    expect(hasFinishedSuccessfully(GAPPY_RUN)).toBe(true);
  });

  test.each([
    ["pending", PENDING_RUN],
    ["failed", FAILED_RUN],
  ])("is false for a %s run, whose bar counts were never written", (_label, run) => {
    expect(hasFinishedSuccessfully(run)).toBe(false);
  });
});

describe("listResultCounts", () => {
  test("lists every category the backend reported, in a fixed order with readable names", () => {
    expect(listResultCounts(SUCCEEDED_RUN.result_counts)).toEqual([
      { key: "swing_points", label: "Swing", count: 10647 },
      { key: "market_structures", label: "結構突破", count: 3948 },
      { key: "displacements", label: "Displacement", count: 1105 },
      { key: "fair_value_gaps", label: "FVG", count: 9472 },
      { key: "order_blocks", label: "Order Block", count: 1586 },
      { key: "liquidity_zones", label: "流動性價位", count: 18190 },
      { key: "liquidity_events", label: "流動性事件", count: 27073 },
      { key: "premium_discount_zones", label: "Dealing Range", count: 3296 },
      { key: "trading_sessions", label: "交易時段", count: 7629 },
      { key: "opening_prices", label: "開盤價", count: 2180 },
    ]);
  });

  test("shows a category the frontend has never seen under its own key, after the known ones", () => {
    expect(listResultCounts({ setups: 3, swing_points: 2 })).toEqual([
      { key: "swing_points", label: "Swing", count: 2 },
      { key: "setups", label: "setups", count: 3 },
    ]);
  });

  test("lists nothing for a run that has not produced results", () => {
    expect(listResultCounts(null)).toEqual([]);
  });
});

describe("describeAnalysisRuns", () => {
  test("says it is reading before the backend answers", () => {
    expect(describeAnalysisRuns({ kind: "loading" })).toBe("正在讀取分析紀錄…");
  });

  test("says so when the list cannot be loaded", () => {
    const view = { kind: "error", error: BACKEND_UNREACHABLE, lastSuccessAt: null } as const;

    expect(describeAnalysisRuns(view)).toBe("目前無法取得分析紀錄。");
  });

  test("counts the runs, and the ones still in progress, from the list itself", () => {
    const runs = [SUCCEEDED_RUN, PENDING_RUN, FAILED_RUN];

    expect(describeAnalysisRuns({ kind: "ready", data: runs, refreshError: null })).toBe(
      "最近 3 次分析，其中 1 次進行中。",
    );
  });

  test("leaves out the progress note when every run has finished", () => {
    const runs = [SUCCEEDED_RUN, FAILED_RUN];

    expect(describeAnalysisRuns({ kind: "ready", data: runs, refreshError: null })).toBe(
      "最近 2 次分析。",
    );
  });

  test("says there is nothing yet when no analysis has been created", () => {
    expect(describeAnalysisRuns({ kind: "ready", data: [], refreshError: null })).toBe(
      "還沒有任何分析。",
    );
  });
});
