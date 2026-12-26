import { describe, expect, test } from "vitest";

import {
  buildPredictionQuery,
  DEFAULT_PREDICTION_SPLIT,
  describeProbabilityKind,
  PREDICTION_PAGE_SIZE,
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

describe("describeProbabilityKind", () => {
  test("says the probabilities are calibrated and with which method", () => {
    expect(describeProbabilityKind("sigmoid")).toEqual({
      suffix: "（校準後）",
      note: "機率是校準後的（Sigmoid（Platt Scaling））。",
    });
  });

  test("says the probabilities are not calibrated", () => {
    expect(describeProbabilityKind("none")).toEqual({
      suffix: "（未校準）",
      note: "這個模型沒有做校準：機率是模型直接輸出的，沒有經過校準。",
    });
  });

  test("says so when the spec does not record whether they are calibrated", () => {
    expect(describeProbabilityKind(null)).toEqual({
      suffix: "",
      note: "模型的設定沒有記錄校準方法，無法確定這些機率是否經過校準。",
    });
  });
});
