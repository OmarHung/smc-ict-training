import { describe, expect, test } from "vitest";

import type { ResourceView } from "@/lib/resourceView";
import {
  BACKTEST_JOBS,
  FAILED_JOB,
  FEW_TRADES_RESULT,
  IN_SAMPLE_DETAIL,
  IN_SAMPLE_RESULT,
  NO_TRADES_RESULT,
  OUT_OF_SAMPLE_DETAIL,
  OUT_OF_SAMPLE_RESULT,
  PENDING_JOB,
  RULE_JOB,
  RULE_RESULT,
  RULE_VARIANT,
  RUNNING_JOB,
} from "@/test/backtestFixtures";
import { BACKEND_UNREACHABLE } from "@/test/fixtures";
import type { BacktestJob } from "@/types/backtest";

import { describeVerdict } from "./backtestLabels";
import {
  backtestHref,
  BACKTESTS_HREF,
  BEFORE_COSTS_LABEL,
  canRetryBacktest,
  COSTS_INCLUDED_NOTE,
  defaultVariant,
  describeBacktests,
  describeInSample,
  describeSmallSample,
  hasUnknownSamplePeriod,
  isPerformanceOverstated,
  describeRetryAction,
  findBaseline,
  hasInSampleTrades,
  resolveReturnTone,
  resolveVerdict,
} from "./backtests";

function ready(jobs: readonly BacktestJob[]): ResourceView<readonly BacktestJob[]> {
  return { kind: "ready", data: jobs, refreshError: null };
}

describe("backtestHref", () => {
  test("links to the detail page of the backtest", () => {
    expect(backtestHref(RULE_JOB.id)).toBe(`/backtests/${RULE_JOB.id}`);
  });

  test("escapes an id that is not safe in a path", () => {
    expect(backtestHref("a/b c")).toBe("/backtests/a%2Fb%20c");
  });

  test("puts the detail pages under the list", () => {
    expect(backtestHref(RULE_JOB.id).startsWith(`${BACKTESTS_HREF}/`)).toBe(true);
  });
});

describe("canRetryBacktest", () => {
  test.each([PENDING_JOB, RUNNING_JOB, FAILED_JOB])("offers a retry for a $status backtest", (job) => {
    expect(canRetryBacktest(job)).toBe(true);
  });

  test("does not offer a retry once the backtest has succeeded", () => {
    expect(canRetryBacktest(RULE_JOB)).toBe(false);
  });
});

describe("describeRetryAction", () => {
  test("calls it a rerun for a failed backtest", () => {
    expect(describeRetryAction(FAILED_JOB)).toEqual({ idle: "重新執行", busy: "重新執行中…" });
  });

  test.each([PENDING_JOB, RUNNING_JOB])(
    "calls it a redispatch for a $status backtest, which the backend only queues again",
    (job) => {
      expect(describeRetryAction(job)).toEqual({ idle: "重新派送", busy: "重新派送中…" });
    },
  );
});

describe("describeBacktests", () => {
  test("says the backtests are loading", () => {
    expect(describeBacktests({ kind: "loading" })).toBe("正在讀取回測…");
  });

  test("says the backtests cannot be fetched", () => {
    const view: ResourceView<readonly BacktestJob[]> = {
      kind: "error",
      error: BACKEND_UNREACHABLE,
      lastSuccessAt: null,
    };

    expect(describeBacktests(view)).toBe("目前無法取得回測。");
  });

  test("says there are no backtests yet", () => {
    expect(describeBacktests(ready([]))).toBe("還沒有任何回測。");
  });

  test("counts the backtests when none is in progress", () => {
    expect(describeBacktests(ready(BACKTEST_JOBS))).toBe(`最近 ${BACKTEST_JOBS.length} 個回測。`);
  });

  test("adds how many backtests are waiting or running", () => {
    const jobs = [PENDING_JOB, RUNNING_JOB, FAILED_JOB, RULE_JOB];

    expect(describeBacktests(ready(jobs))).toBe("最近 4 個回測，其中 2 個進行中。");
  });
});

describe("cost wording", () => {
  test("names every cost that the figures are net of", () => {
    expect(COSTS_INCLUDED_NOTE).toBe("已扣除交易成本（手續費、滑價與點差、資金費率）");
  });

  test("labels figures before costs", () => {
    expect(BEFORE_COSTS_LABEL).toBe("未扣成本");
  });
});

describe("hasInSampleTrades", () => {
  test("is true for a strategy with trades from the period the model was trained on", () => {
    expect(IN_SAMPLE_RESULT.in_sample_trades).toBeGreaterThan(0);
    expect(hasInSampleTrades(IN_SAMPLE_RESULT)).toBe(true);
  });

  test("is false for the baseline, which has no model", () => {
    expect(RULE_RESULT.in_sample_trades).toBeNull();
    expect(hasInSampleTrades(RULE_RESULT)).toBe(false);
  });

  test("is false when every trade is out of sample", () => {
    expect(hasInSampleTrades({ in_sample_trades: 0 })).toBe(false);
  });
});

describe("hasUnknownSamplePeriod", () => {
  // 後端分不出樣本外的期間時（資料集沒有可用的時間切分），AI 策略的 in_sample_trades 是 null
  const UNKNOWN = { is_baseline: false, in_sample_trades: null, trade_count: 120 };

  test("is true for an AI strategy whose training period the backend does not know", () => {
    expect(hasUnknownSamplePeriod(UNKNOWN)).toBe(true);
  });

  test("is false for the baseline, which has no model", () => {
    expect(hasUnknownSamplePeriod({ ...UNKNOWN, is_baseline: true })).toBe(false);
  });

  test("is false once the backend has counted the in-sample trades, even when there are none", () => {
    expect(hasUnknownSamplePeriod({ ...UNKNOWN, in_sample_trades: 0 })).toBe(false);
  });

  test("is false for a strategy that never traded", () => {
    expect(hasUnknownSamplePeriod({ ...UNKNOWN, trade_count: 0 })).toBe(false);
  });
});

describe("isPerformanceOverstated", () => {
  test.each([
    ["has in-sample trades", { is_baseline: false, in_sample_trades: 135, trade_count: 179 }, true],
    ["has an unknown training period", { is_baseline: false, in_sample_trades: null, trade_count: 120 }, true],
    ["is entirely out of sample", { is_baseline: false, in_sample_trades: 0, trade_count: 39 }, false],
    ["is the baseline", { is_baseline: true, in_sample_trades: null, trade_count: 144 }, false],
  ])("for a strategy that %s", (_label, result, expected) => {
    expect(isPerformanceOverstated(result)).toBe(expected);
  });
});

describe("describeInSample", () => {
  test("says the out-of-sample boundary is unknown for an AI strategy without one", () => {
    expect(
      describeInSample({ is_baseline: false, in_sample_trades: null, trade_count: 120 }),
    ).toBe("不知道樣本外的界線：不能當作模型有效的證據");
  });

  test("says how many of the trades are in sample and that the performance is overstated", () => {
    const { in_sample_trades: inSample, trade_count: total } = IN_SAMPLE_RESULT;

    expect(describeInSample(IN_SAMPLE_RESULT)).toBe(`含樣本內 ${inSample} / ${total} 筆：績效高估`);
  });

  test("groups thousands in both counts", () => {
    expect(
      describeInSample({ is_baseline: false, in_sample_trades: 1350, trade_count: 18300 }),
    ).toBe(
      "含樣本內 1,350 / 18,300 筆：績效高估",
    );
  });

  test.each([
    ["the baseline has no model", { is_baseline: true, in_sample_trades: null, trade_count: 65 }],
    ["every trade is out of sample", { is_baseline: false, in_sample_trades: 0, trade_count: 65 }],
  ])("has no marker when %s", (_label, result) => {
    expect(describeInSample(result)).toBeNull();
  });
});

describe("describeSmallSample", () => {
  test("says how few trades there are and that the sample is too small", () => {
    expect(describeSmallSample({ is_small_sample: true, trade_count: 5 })).toBe(
      "只有 5 筆交易：樣本太少",
    );
  });

  test("has no marker for a strategy with enough trades", () => {
    expect(describeSmallSample({ is_small_sample: false, trade_count: 144 })).toBeNull();
  });

  test("leaves a strategy that never traded to its own marker", () => {
    expect(describeSmallSample({ is_small_sample: true, trade_count: 0 })).toBeNull();
  });
});

describe("resolveReturnTone", () => {
  const OUT_OF_SAMPLE = {
    is_baseline: false,
    in_sample_trades: 0,
    trade_count: 40,
    is_small_sample: false,
  };

  test("never uses the profit colour for a gain of an AI strategy with an unknown training period", () => {
    const unknown = { ...OUT_OF_SAMPLE, in_sample_trades: null, trade_count: 120 };

    expect(resolveReturnTone({ ...unknown, total_return_pct: 180.5 })).toBe("overstated");
  });

  test("never uses the profit colour for a gain made on too few trades", () => {
    const fewTrades = {
      is_baseline: true,
      in_sample_trades: null,
      trade_count: 5,
      is_small_sample: true,
    };

    expect(resolveReturnTone({ ...fewTrades, total_return_pct: 0.1 })).toBe("uncertain");
  });

  test("still shows a loss made on too few trades as a loss", () => {
    const fewTrades = {
      is_baseline: true,
      in_sample_trades: null,
      trade_count: 5,
      is_small_sample: true,
    };

    expect(resolveReturnTone({ ...fewTrades, total_return_pct: -2.65 })).toBe("negative");
  });

  test("calls a gain that is both in sample and on few trades overstated", () => {
    const result = { is_baseline: false, in_sample_trades: 3, trade_count: 3, is_small_sample: true };

    expect(resolveReturnTone({ ...result, total_return_pct: 4 })).toBe("overstated");
  });

  test("uses the profit colour for a gain made entirely out of sample", () => {
    expect(resolveReturnTone({ ...OUT_OF_SAMPLE, total_return_pct: 12.5 })).toBe("positive");
  });

  test("uses the profit colour for a gain of the baseline", () => {
    const baseline = {
      is_baseline: true,
      in_sample_trades: null,
      trade_count: 40,
      is_small_sample: false,
      total_return_pct: 12.5,
    };

    expect(resolveReturnTone(baseline)).toBe("positive");
  });

  test("uses the loss colour for a loss, in sample or not", () => {
    expect(resolveReturnTone({ ...OUT_OF_SAMPLE, total_return_pct: -3.2 })).toBe("negative");
    expect(
      resolveReturnTone({
        is_baseline: false,
        in_sample_trades: 10,
        trade_count: 40,
        is_small_sample: false,
        total_return_pct: -3.2,
      }),
    ).toBe("negative");
  });

  test("never uses the profit colour for a gain that includes in-sample trades", () => {
    expect(IN_SAMPLE_RESULT.total_return_pct).toBeGreaterThan(0);
    expect(resolveReturnTone(IN_SAMPLE_RESULT)).toBe("overstated");
  });

  test("is neutral for a strategy that never traded", () => {
    expect(NO_TRADES_RESULT.trade_count).toBe(0);
    expect(resolveReturnTone(NO_TRADES_RESULT)).toBe("neutral");
  });

  test("is neutral when the return is exactly zero", () => {
    expect(resolveReturnTone({ ...OUT_OF_SAMPLE, total_return_pct: 0 })).toBe("neutral");
  });
});

describe("resolveVerdict", () => {
  test("has no verdict for the baseline, which is what the others are compared with", () => {
    expect(RULE_RESULT.verdict).toBeNull();
    expect(resolveVerdict(RULE_RESULT)).toBeNull();
  });

  test.each([
    ["an in-sample strategy", IN_SAMPLE_RESULT],
    ["a strategy with few trades", FEW_TRADES_RESULT],
    ["an out-of-sample strategy", OUT_OF_SAMPLE_RESULT],
  ])("shows the backend's verdict for %s and nothing else", (_label, result) => {
    expect(result.verdict).not.toBeNull();
    expect(resolveVerdict(result)).toEqual(describeVerdict(result.verdict ?? ""));
  });

  test("does not turn a large in-sample return into good news", () => {
    const verdict = resolveVerdict(IN_SAMPLE_RESULT);

    expect(IN_SAMPLE_RESULT.total_return_pct).toBeGreaterThan(0);
    expect(verdict?.tone).not.toBe("positive");
  });
});

describe("findBaseline", () => {
  test("finds the pure-rule strategy among the results", () => {
    expect(findBaseline(IN_SAMPLE_DETAIL.results)?.variant).toBe(RULE_VARIANT);
  });

  test("finds nothing while the backtest has no results", () => {
    expect(findBaseline(PENDING_JOB.results)).toBeNull();
  });

  test("finds nothing when no result is marked as the baseline", () => {
    const filtersOnly = OUT_OF_SAMPLE_DETAIL.results.filter((result) => !result.is_baseline);

    expect(filtersOnly.length).toBeGreaterThan(0);
    expect(findBaseline(filtersOnly)).toBeNull();
  });
});

describe("defaultVariant", () => {
  test("starts on the baseline", () => {
    expect(defaultVariant(IN_SAMPLE_DETAIL.results)).toBe(RULE_VARIANT);
  });

  test("starts on the baseline even when it is not listed first", () => {
    const reversed = [...IN_SAMPLE_DETAIL.results].reverse();

    expect(reversed[0]?.is_baseline).toBe(false);
    expect(defaultVariant(reversed)).toBe(RULE_VARIANT);
  });

  test("starts on the first strategy when none is marked as the baseline", () => {
    const filtersOnly = OUT_OF_SAMPLE_DETAIL.results.filter((result) => !result.is_baseline);

    expect(defaultVariant(filtersOnly)).toBe(filtersOnly[0]?.variant);
  });

  test("has nothing to start on while the backtest has no results", () => {
    expect(defaultVariant([])).toBeNull();
  });
});
