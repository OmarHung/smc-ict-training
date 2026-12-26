import { describe, expect, test } from "vitest";

import type { ResourceView } from "@/lib/resourceView";
import { ApiError } from "@/services/apiError";
import {
  EXPECTED_R_VARIANT,
  FAILED_DETAIL,
  IN_SAMPLE_DETAIL,
  PENDING_DETAIL,
  RULE_DETAIL,
  RULE_VARIANT,
} from "@/test/backtestFixtures";
import { BACKEND_UNREACHABLE } from "@/test/fixtures";
import type { BacktestDetail } from "@/types/backtest";

import {
  describeBacktestState,
  describeProgress,
  isBacktestMissing,
  pickResult,
} from "./backtestDetailState";

const NOT_FOUND = new ApiError({ code: "NOT_FOUND", message: "找不到這個回測", status: 404 });

function ready(job: BacktestDetail): ResourceView<BacktestDetail> {
  return { kind: "ready", data: job, refreshError: null };
}

function failed(error: ApiError): ResourceView<BacktestDetail> {
  return { kind: "error", error, lastSuccessAt: null };
}

const RUNNING_DETAIL: BacktestDetail = { ...PENDING_DETAIL, status: "running", stage: "simulating" };

describe("isBacktestMissing", () => {
  test("is true only when the backend says the backtest does not exist", () => {
    expect(isBacktestMissing(failed(NOT_FOUND))).toBe(true);
  });

  test.each([
    ["the backend cannot be reached", failed(BACKEND_UNREACHABLE)],
    ["the backtest is still loading", { kind: "loading" } as const],
    ["the backtest was found", ready(RULE_DETAIL)],
  ])("is false when %s", (_label, view) => {
    expect(isBacktestMissing(view)).toBe(false);
  });
});

describe("describeBacktestState", () => {
  test("says the backtest is being read while it loads", () => {
    expect(describeBacktestState({ kind: "loading" })).toBe("正在讀取回測…");
  });

  test("says the backtest was not found when the backend does not have it", () => {
    expect(describeBacktestState(failed(NOT_FOUND))).toBe("找不到這個回測。");
  });

  test("says the backtest cannot be fetched on any other failure", () => {
    expect(describeBacktestState(failed(BACKEND_UNREACHABLE))).toBe("目前無法取得這個回測。");
  });

  test.each([
    ["a pending backtest", PENDING_DETAIL, "回測在等待執行，還沒有結果。"],
    ["a running backtest", RUNNING_DETAIL, "回測執行中（階段：撮合交易 Simulating），還沒有結果。"],
    ["a running backtest without a stage", { ...RUNNING_DETAIL, stage: null }, "回測執行中，還沒有結果。"],
    ["a failed backtest", FAILED_DETAIL, "回測失敗，沒有結果。"],
    ["a finished backtest", IN_SAMPLE_DETAIL, "回測已完成，共 4 個策略。"],
  ])("describes %s", (_label, job, expected) => {
    expect(describeBacktestState(ready(job))).toBe(expected);
  });
});

describe("describeProgress", () => {
  test("says a pending backtest has no results yet", () => {
    expect(describeProgress(PENDING_DETAIL)).toBe(
      "回測在等待執行，還沒有任何結果。開始執行之後這裡會顯示目前的階段。",
    );
  });

  test("names the stage a running backtest has reached", () => {
    expect(describeProgress(RUNNING_DETAIL)).toBe(
      "回測執行中，目前的階段：撮合交易 Simulating。完成之後這裡會顯示績效報告、權益曲線與交易明細。",
    );
  });

  test("does not invent a stage for a running backtest that reported none", () => {
    expect(describeProgress({ status: "running", stage: null })).toBe(
      "回測執行中，還沒有任何結果。完成之後這裡會顯示績效報告、權益曲線與交易明細。",
    );
  });

  test("names the stage a failed backtest stopped at", () => {
    expect(describeProgress(FAILED_DETAIL)).toBe(
      "回測在「偵測 Setup Detecting」這個階段失敗，沒有任何結果。",
    );
  });

  test("says a failed backtest has no results when the stage is unknown", () => {
    expect(describeProgress({ status: "failed", stage: null })).toBe("回測失敗，沒有任何結果。");
  });

  test("says so when a finished backtest came back without any strategy", () => {
    expect(describeProgress({ status: "succeeded", stage: null })).toBe(
      "回測已經完成，但後端沒有回傳任何策略的結果。",
    );
  });
});

describe("pickResult", () => {
  const { results } = IN_SAMPLE_DETAIL;

  test("starts on the baseline before anything is chosen", () => {
    expect(pickResult(results, null)?.variant).toBe(RULE_VARIANT);
  });

  test("returns the strategy that was chosen", () => {
    expect(pickResult(results, EXPECTED_R_VARIANT)?.variant).toBe(EXPECTED_R_VARIANT);
  });

  test("goes back to the baseline when the chosen strategy is no longer in the results", () => {
    expect(pickResult(results, "ai:removed")?.variant).toBe(RULE_VARIANT);
  });

  test("falls back to the first strategy when none is marked as the baseline", () => {
    const withoutBaseline = results.filter((result) => !result.is_baseline);

    expect(pickResult(withoutBaseline, "ai:removed")).toBe(withoutBaseline[0]);
  });

  test("is null when the backtest has no results", () => {
    expect(pickResult([], null)).toBeNull();
    expect(pickResult([], RULE_VARIANT)).toBeNull();
  });
});
