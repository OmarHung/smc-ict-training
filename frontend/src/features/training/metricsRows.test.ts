import { describe, expect, test } from "vitest";

import { CLASSIFICATION_METRICS, REGRESSION_METRICS } from "@/test/trainingFixtures";

import {
  describeIntervalVerdict,
  listClassificationComparisons,
  listClassificationRows,
  listRegressionComparisons,
  listRegressionRows,
  orderSplits,
  orderTargets,
} from "./metricsRows";

describe("orderSplits", () => {
  test("puts train, validation and test in that order, whatever order the report uses", () => {
    expect(orderSplits(["test", "train", "validation"])).toEqual(["train", "validation", "test"]);
  });

  test("keeps splits the frontend does not know after the known ones", () => {
    expect(orderSplits(["holdout", "test"])).toEqual(["test", "holdout"]);
  });
});

describe("orderTargets", () => {
  test("puts the net R first, the target the verdict is about", () => {
    expect(orderTargets(["bars_held", "mae_r", "realized_r_net", "mfe_r"])).toEqual([
      "realized_r_net",
      "mfe_r",
      "mae_r",
      "bars_held",
    ]);
  });
});

describe("listClassificationRows", () => {
  test("lists before calibration, after calibration and the baseline side by side for each split", () => {
    const rows = listClassificationRows(CLASSIFICATION_METRICS);

    expect(rows.map(({ split, variant }) => [split, variant])).toEqual([
      ["train", "uncalibrated"],
      ["test", "uncalibrated"],
      ["test", "calibrated"],
      ["test", "baseline"],
    ]);
  });

  test("carries the metrics of each row unchanged", () => {
    const [, , calibrated] = listClassificationRows(CLASSIFICATION_METRICS);

    expect(calibrated.metrics).toBe(CLASSIFICATION_METRICS.splits?.test.calibrated);
    expect(calibrated.key).toBe("test:calibrated");
  });

  test("lists nothing when the report has no splits", () => {
    expect(listClassificationRows({ ...CLASSIFICATION_METRICS, splits: null })).toEqual([]);
  });
});

describe("listClassificationComparisons", () => {
  test("lists the comparison with the baseline for the splits that have one", () => {
    const rows = listClassificationComparisons(CLASSIFICATION_METRICS);

    expect(rows.map(({ split }) => split)).toEqual(["test"]);
    expect(rows[0].comparison).toBe(CLASSIFICATION_METRICS.splits?.test.comparison);
  });
});

describe("listRegressionRows", () => {
  test("lists the model and the baseline for each target of each split", () => {
    const rows = listRegressionRows(REGRESSION_METRICS);

    expect(rows.map(({ split, target, source }) => [split, target, source])).toEqual([
      ["test", "realized_r_net", "model"],
      ["test", "realized_r_net", "baseline"],
      ["test", "bars_held", "model"],
    ]);
  });

  test("lists nothing when the report has no splits", () => {
    expect(listRegressionRows({ ...REGRESSION_METRICS, splits: null })).toEqual([]);
  });
});

describe("listRegressionComparisons", () => {
  test("lists the comparison with the baseline for each target", () => {
    const rows = listRegressionComparisons(REGRESSION_METRICS);

    expect(rows.map(({ key, target }) => [key, target])).toEqual([
      ["test:realized_r_net", "realized_r_net"],
      ["test:bars_held", "bars_held"],
    ]);
  });
});

describe("describeIntervalVerdict", () => {
  const interval = { mean: 0.03, low: -0.01, high: 0.08, confidence_level: 0.95, is_positive: null };

  test("says better only when the backend marked the whole interval above zero", () => {
    expect(describeIntervalVerdict({ ...interval, low: 0.01, is_better: true })).toEqual({
      label: "比基準好",
      tone: "positive",
    });
  });

  test("says not better when the interval includes zero", () => {
    expect(describeIntervalVerdict({ ...interval, is_better: false })).toEqual({
      label: "沒有比基準好",
      tone: "warning",
    });
  });

  test("says worse when the whole interval is below zero", () => {
    const worse = { ...interval, mean: -0.2, low: -0.3, high: -0.1, is_better: false };

    expect(describeIntervalVerdict(worse)).toEqual({ label: "比基準差", tone: "negative" });
  });

  test("draws no conclusion when the report does not have one", () => {
    expect(describeIntervalVerdict(null)).toBeNull();
    expect(describeIntervalVerdict({ ...interval, is_better: null })).toBeNull();
  });
});
