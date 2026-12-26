import { describe, expect, test } from "vitest";

import {
  buildPredictionQuery,
  DEFAULT_PREDICTION_SPLIT,
  describeProbabilityKind,
  PREDICTION_PAGE_SIZE,
  readTpRule,
} from "./predictionQuery";

describe("buildPredictionQuery", () => {
  test("asks for one page of one split", () => {
    expect(buildPredictionQuery("validation", 50)).toEqual({
      split: "validation",
      limit: PREDICTION_PAGE_SIZE,
      offset: 50,
    });
  });

  test("starts on the test set, the only data the model and the calibrator never saw", () => {
    expect(DEFAULT_PREDICTION_SPLIT).toBe("test");
  });
});

const SIGMOID_RULE = { kind: "sigmoid", slope: 1.4, intercept: -0.2, thresholds: [], values: [] };

describe("describeProbabilityKind", () => {
  test("says the probabilities are calibrated and with which method", () => {
    expect(describeProbabilityKind("sigmoid")).toEqual({
      suffix: "（校準後）",
      tpSuffix: "（校準後）",
      note: "機率是校準後的（Sigmoid（Platt Scaling））。",
      tpCalibration: "calibrated",
    });
  });

  test("says the probabilities are not calibrated", () => {
    expect(describeProbabilityKind("none")).toEqual({
      suffix: "（未校準）",
      tpSuffix: "（未校準）",
      note: "這個模型沒有做校準：機率是模型直接輸出的，沒有經過校準。",
      tpCalibration: "raw",
    });
  });

  test("says so when the spec does not record whether they are calibrated", () => {
    expect(describeProbabilityKind(null)).toEqual({
      suffix: "",
      tpSuffix: "",
      note: "模型的設定沒有記錄校準方法，無法確定這些機率是否經過校準。",
      tpCalibration: "unknown",
    });
  });

  test("treats a rising sigmoid as an ordinary calibration", () => {
    expect(describeProbabilityKind("sigmoid", SIGMOID_RULE).tpCalibration).toBe("calibrated");
  });

  test("says the calibration reverses the ranking when the take-profit slope is negative", () => {
    const kind = describeProbabilityKind("sigmoid", { ...SIGMOID_RULE, slope: -0.12 });

    expect(kind.tpCalibration).toBe("inverted");
    expect(kind.tpSuffix).toBe("（校準後）");
    expect(kind.note).toBe(
      "機率是校準後的（Sigmoid（Platt Scaling））。停利類別的校準斜率是負的：校準把模型原本的排序反了過來。",
    );
  });

  test("marks the take-profit probability as uncalibrated when its class could not be fitted", () => {
    const kind = describeProbabilityKind("sigmoid", {
      kind: "identity",
      slope: null,
      intercept: null,
      thresholds: null,
      values: null,
    });

    expect(kind.suffix).toBe("（校準後）");
    expect(kind.tpSuffix).toBe("（未校準）");
    expect(kind.tpCalibration).toBe("raw");
    expect(kind.note).toContain("停利這個類別沒有被校準");
  });

  test("ignores the fitted rule when the model was not calibrated at all", () => {
    expect(describeProbabilityKind("none", { ...SIGMOID_RULE, slope: -1 }).tpCalibration).toBe("raw");
  });

  test("an isotonic rule never reverses the ranking", () => {
    const kind = describeProbabilityKind("isotonic", {
      kind: "isotonic",
      slope: null,
      intercept: null,
      thresholds: [0.1, 0.9],
      values: [0.2, 0.6],
    });

    expect(kind.tpCalibration).toBe("calibrated");
  });
});

describe("readTpRule", () => {
  test("is null until the evaluation report is available", () => {
    expect(readTpRule(undefined)).toBeNull();
    expect(readTpRule(null)).toBeNull();
    expect(readTpRule({ method: "sigmoid", fitted_on: "validation", parameters: null })).toBeNull();
  });

  test("picks the rule of the take-profit class", () => {
    const calibration = {
      method: "sigmoid",
      fitted_on: "validation",
      parameters: { tp: SIGMOID_RULE, sl: { ...SIGMOID_RULE, slope: -3 } },
    };

    expect(readTpRule(calibration)).toEqual(SIGMOID_RULE);
  });
});
