import { describe, expect, test } from "vitest";

import { describeDirection } from "@/lib/setupLabels";
import { DATASET_STATISTICS } from "@/test/datasetFixtures";

import {
  formatAverageR,
  formatShare,
  listCounts,
  listMissingFeatures,
  listOutcomeGroups,
  listOutcomeRows,
  listSplitRows,
} from "./datasetStatistics";

const { samples, splits, features, labels } = DATASET_STATISTICS.statistics;

describe("formatShare", () => {
  test.each([
    [0.375, "37.5%"],
    [1 / 3, "33.3%"],
    [0, "0.0%"],
    [1, "100.0%"],
  ])("shows %d as %s", (value, expected) => {
    expect(formatShare(value)).toBe(expected);
  });

  test("shows a dash when there is nothing to divide by", () => {
    expect(formatShare(null)).toBe("—");
  });
});

describe("formatAverageR", () => {
  test("shows the sign, so a loss is not mistaken for a gain", () => {
    expect(formatAverageR(0.125)).toBe("+0.13 R");
    expect(formatAverageR(-0.05)).toBe("-0.05 R");
  });

  test("shows a dash when no sample was filled", () => {
    expect(formatAverageR(null)).toBe("—");
  });
});

describe("listOutcomeRows", () => {
  test("keeps the groups in the backend's order and shows unknown codes as they are", () => {
    const rows = listOutcomeRows(samples.by_session);

    expect(rows.map(({ key, label, summary }) => [key, label, summary.samples])).toEqual([
      ["london", "london", 8],
      ["new_york", "new_york", 12],
      ["none", "none", 2],
    ]);
  });

  test("names the groups with the given labels", () => {
    const rows = listOutcomeRows(samples.by_direction, describeDirection);

    expect(rows.map((row) => row.label)).toEqual(["做多 Long", "做空 Short"]);
  });
});

describe("listOutcomeGroups", () => {
  test("starts with the whole dataset, then definition, direction, session and market regime", () => {
    const rows = listOutcomeGroups(samples);

    expect(rows.map(({ group, label }) => `${group}/${label}`)).toEqual([
      "整體/全部",
      "定義/order_block_retest_1h",
      "定義/sweep_mss_fvg_15m",
      "方向/做多 Long",
      "方向/做空 Short",
      "時段/london",
      "時段/new_york",
      "時段/none",
      "趨勢/bull_trend",
      "趨勢/sideway",
      "波動/high_volatility",
      "波動/normal_volatility",
    ]);
    expect(new Set(rows.map((row) => row.key)).size).toBe(rows.length);
  });
});

describe("listSplitRows", () => {
  test("lists the three segments in chronological order with their sample counts", () => {
    expect(listSplitRows(splits).map(({ role, label, segment }) => [role, label, segment.samples])).toEqual([
      ["train", "訓練 Train", 14],
      ["validation", "驗證 Validation", 3],
      ["test", "測試 Test", 2],
    ]);
  });

  test("leaves out a segment the dataset does not have", () => {
    const rows = listSplitRows({ ...splits, validation: null });

    expect(rows.map((row) => row.role)).toEqual(["train", "test"]);
  });
});

describe("listCounts", () => {
  test("lists each code with its count, largest first", () => {
    expect(listCounts(labels.resolution).map(({ key, count }) => [key, count])).toEqual([
      ["bar", 12],
      ["lower_timeframe", 5],
      ["conservative_same_bar", 2],
      ["not_filled", 1],
    ]);
  });

  test("orders codes with the same count by name, so the list does not jump around", () => {
    const counts = listCounts({ not_filled: 3, bar: 3, lower_timeframe: 7 });

    expect(counts.map(({ key }) => key)).toEqual(["lower_timeframe", "bar", "not_filled"]);
  });

  test("names the codes with the given labels", () => {
    const [first] = listCounts(labels.resolution, (code) => `<${code}>`);

    expect(first.label).toBe("<bar>");
  });
});

describe("listMissingFeatures", () => {
  test("lists the features with missing values, worst first", () => {
    const missing = listMissingFeatures({
      ...features,
      missing_ratio: { htf_range_position: 0.05, atr_ratio: 0.5 },
    });

    expect(missing).toEqual([
      { name: "atr_ratio", ratio: 0.5 },
      { name: "htf_range_position", ratio: 0.05 },
    ]);
  });

  test("orders features that miss equally often by name", () => {
    const missing = listMissingFeatures({
      ...features,
      missing_ratio: { htf_range_position: 0.2, atr_ratio: 0.2 },
    });

    expect(missing.map(({ name }) => name)).toEqual(["atr_ratio", "htf_range_position"]);
  });

  test("is empty when every feature is complete", () => {
    expect(listMissingFeatures({ ...features, missing_ratio: {} })).toEqual([]);
  });
});
