import { describe, expect, test } from "vitest";

import {
  FEW_TRADES_RESULT,
  IN_SAMPLE_DETAIL,
  IN_SAMPLE_RESULT,
  NO_TRADES_RESULT,
  OUT_OF_SAMPLE_DETAIL,
  OUT_OF_SAMPLE_RESULT,
  RULE_DETAIL,
} from "@/test/backtestFixtures";
import type { BacktestResult } from "@/types/backtest";

import { NO_OVERALL_VERDICT } from "./backtestLabels";
import {
  buildComparisonRows,
  describeInSampleShare,
  describeSeenPeriod,
  describeSelectionCounts,
  listAiResults,
} from "./comparisonRows";

function rowOf(results: readonly BacktestResult[], variant: string) {
  const row = buildComparisonRows(results).find(
    (candidate) => candidate.result.variant === variant,
  );
  if (row === undefined) {
    throw new Error(`比較裡沒有策略 ${variant}`);
  }
  return row;
}

describe("listAiResults", () => {
  test("leaves the baseline out", () => {
    const variants = listAiResults(IN_SAMPLE_DETAIL.results).map((result) => result.variant);

    expect(variants).toEqual([
      FEW_TRADES_RESULT.variant,
      NO_TRADES_RESULT.variant,
      IN_SAMPLE_RESULT.variant,
    ]);
  });

  test("is empty for a rule-only backtest", () => {
    expect(listAiResults(RULE_DETAIL.results)).toEqual([]);
  });
});

describe("describeSelectionCounts", () => {
  test("counts the baseline trades the model kept and removed, and the ones it added", () => {
    const segment = OUT_OF_SAMPLE_RESULT.comparison?.out_of_sample ?? null;

    expect(describeSelectionCounts(segment)).toBe("留下 24 / 濾掉 82 / 新增 19");
  });

  test("shows zeros as zeros when the segment has no baseline trades", () => {
    const segment = IN_SAMPLE_RESULT.comparison?.out_of_sample ?? null;

    expect(describeSelectionCounts(segment)).toBe("留下 0 / 濾掉 0 / 新增 48");
  });

  test("is a dash when the comparison has no such segment", () => {
    expect(describeSelectionCounts(null)).toBe("—");
  });

  test("shows a dash for each count the segment left out", () => {
    const segment = OUT_OF_SAMPLE_RESULT.comparison?.out_of_sample;
    if (segment === null || segment === undefined) {
      throw new Error("樣本沒有樣本外的比較");
    }

    const counts = describeSelectionCounts({ ...segment, kept: null, removed: null, added: null });

    expect(counts).toBe("留下 — / 濾掉 — / 新增 —");
  });
});

describe("describeInSampleShare", () => {
  test("shows how many of the trades were opened inside the period the model had seen", () => {
    expect(describeInSampleShare(IN_SAMPLE_RESULT)).toBe("135 / 183");
    expect(describeInSampleShare(OUT_OF_SAMPLE_RESULT)).toBe("0 / 43");
  });

  test("says the count is unknown when the backend could not count the in-sample trades", () => {
    // 比較表只列 AI 策略：這裡的 null 代表後端分不出樣本外的期間，不是「沒有」
    expect(describeInSampleShare({ in_sample_trades: null, trade_count: 120 })).toBe("不知道");
  });
});

describe("buildComparisonRows", () => {
  test("has one row per ai strategy, in the order the backend returned them", () => {
    const variants = buildComparisonRows(IN_SAMPLE_DETAIL.results).map(
      (row) => row.result.variant,
    );

    expect(variants).toEqual([
      FEW_TRADES_RESULT.variant,
      NO_TRADES_RESULT.variant,
      IN_SAMPLE_RESULT.variant,
    ]);
  });

  test("is empty when the backtest only has the baseline", () => {
    expect(buildComparisonRows(RULE_DETAIL.results)).toEqual([]);
  });

  test("shows the out-of-sample selection lift with its interval", () => {
    const row = rowOf(OUT_OF_SAMPLE_DETAIL.results, OUT_OF_SAMPLE_RESULT.variant);

    expect(row).toEqual({
      result: OUT_OF_SAMPLE_RESULT,
      outOfSampleLift: "+0.08 R（-0.50 R ～ +0.67 R）",
      outOfSampleCounts: "留下 24 / 濾掉 82 / 新增 19",
      overallCounts: "留下 24 / 濾掉 82 / 新增 19",
      overallVerdict: { label: "看不出差別", tone: "warning" },
      inSampleShare: "0 / 43",
      seenPeriod: "2026-10-28 14:50 UTC 之前",
    });
  });

  test("shows where the period the model saw starts when the backend knows it", () => {
    // 訓練資料之前成立的 Setup 也算樣本外：看過的期間有開頭也有結尾
    const comparison = OUT_OF_SAMPLE_RESULT.comparison;
    const result: BacktestResult = {
      ...OUT_OF_SAMPLE_RESULT,
      comparison:
        comparison === null
          ? null
          : { ...comparison, in_sample_from: "2026-03-31T00:00:00+00:00" },
    };

    const [row] = buildComparisonRows([result]);

    expect(row.seenPeriod).toBe("2026-03-31 00:00 UTC ～ 2026-10-28 14:50 UTC");
  });

  test("treats everything before the test segment as seen when the start is not recorded", () => {
    // 這個功能之前存下來的回測沒有 in_sample_from
    const row = rowOf(IN_SAMPLE_DETAIL.results, IN_SAMPLE_RESULT.variant);

    expect(IN_SAMPLE_RESULT.comparison?.in_sample_from).toBeNull();
    expect(row.seenPeriod).toBe("2026-10-28 14:50 UTC 之前");
  });

  test("does not show the in-sample lift of a strategy that has no out-of-sample comparison", () => {
    const row = rowOf(IN_SAMPLE_DETAIL.results, IN_SAMPLE_RESULT.variant);

    // 整段（含樣本內）的挑選提升是 +2.15 R，但那是模型看過答案的期間：畫面上不顯示它。
    expect(IN_SAMPLE_RESULT.comparison?.all?.selection_lift?.mean).toBeCloseTo(2.15, 2);
    expect(row.outOfSampleLift).toBe("—");
    expect(row.outOfSampleCounts).toBe("留下 0 / 濾掉 0 / 新增 48");
    expect(row.overallCounts).toBe("留下 10 / 濾掉 45 / 新增 173");
    expect(row.inSampleShare).toBe("135 / 183");
  });

  test("says no verdict is given on the whole backtest when it includes in-sample trades", () => {
    const row = rowOf(IN_SAMPLE_DETAIL.results, IN_SAMPLE_RESULT.variant);

    expect(row.overallVerdict).toEqual(NO_OVERALL_VERDICT);
    expect(row.overallVerdict?.label).toBe("包含樣本內，不下結論");
  });

  test("says the boundary is unknown when the backend could not tell which trades the model saw", () => {
    // 模型的資料集沒有可用的時間切分：後端附上整段的比較，但不知道界線，也數不出樣本內的筆數
    const comparison = IN_SAMPLE_RESULT.comparison;
    const result: BacktestResult = {
      ...IN_SAMPLE_RESULT,
      in_sample_trades: null,
      out_of_sample_from: null,
      comparison: comparison === null ? null : { ...comparison, out_of_sample: null },
    };

    const [row] = buildComparisonRows([result]);

    expect(row.overallVerdict?.label).toBe("不知道樣本外界線，不下結論");
    expect(row.inSampleShare).toBe("不知道");
    expect(row.seenPeriod).toBe("不知道");
  });

  test("describes the seen period from the result alone when no comparison is attached", () => {
    const result: BacktestResult = { ...IN_SAMPLE_RESULT, comparison: null };

    expect(describeSeenPeriod(result)).toBe("2026-10-28 14:50 UTC 之前");
  });

  test("leaves every comparison figure blank when the backend attached no comparison", () => {
    const result: BacktestResult = {
      ...IN_SAMPLE_RESULT,
      comparison: null,
      out_of_sample_from: null,
    };

    const [row] = buildComparisonRows([result]);

    expect(row).toEqual({
      result,
      outOfSampleLift: "—",
      outOfSampleCounts: "—",
      overallCounts: "—",
      overallVerdict: null,
      inSampleShare: "135 / 183",
      seenPeriod: "不知道",
    });
  });
});
