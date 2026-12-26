import { describe, expect, test } from "vitest";

import {
  describeAlgorithm,
  describeCalibration,
  describeClass,
  describeClassWeight,
  describeExplanationMethod,
  describeExplanationUnit,
  describeGate,
  describeLossMetric,
  describeRanking,
  describeSelectionScore,
  describeStage,
  describeTarget,
  describeTask,
  describeTaskPurpose,
} from "./trainingLabels";

describe("training labels", () => {
  test("names the two kinds of model by what they predict", () => {
    expect(describeTask("classification")).toBe("分類 Classification");
    expect(describeTask("regression")).toBe("迴歸 Regression");
    expect(describeTaskPurpose("classification")).toBe("預測停利 / 停損 / 逾時的機率");
    expect(describeTaskPurpose("regression")).toBe("預測 Expected R");
  });

  test("never calls a model output a win rate", () => {
    const labels = [
      describeClass("tp"),
      describeClass("sl"),
      describeClass("timeout"),
      describeSelectionScore("p_tp"),
      describeRanking("classification"),
    ];

    expect(labels).toEqual([
      "停利 TP",
      "停損 SL",
      "逾時 Timeout",
      "停利機率 p_tp",
      "停利的 ROC AUC",
    ]);
    expect(labels.join("")).not.toContain("勝率");
  });

  test.each([
    [describeAlgorithm, "random_forest", "Random Forest"],
    [describeCalibration, "none", "不校準 None"],
    [describeClassWeight, "balanced", "平衡 Balanced"],
    [describeStage, "training", "訓練模型 Training"],
    [describeLossMetric, "squared_error", "平方誤差 Squared Error"],
    [describeTarget, "realized_r_net", "淨 R realized_r_net"],
    [describeGate, "test_samples", "測試集樣本數"],
    [describeGate, "score_direction", "分數的方向沒有被校準反過來"],
    [describeGate, "training_version", "評估方法的版本"],
    [describeExplanationMethod, "tree_shap", "Tree SHAP"],
    [describeExplanationUnit, "raw_score", "原始分數（log-odds）"],
    [describeSelectionScore, "expected_r", "Expected R"],
  ])("names a known code", (describeCode, code, expected) => {
    expect(describeCode(code)).toBe(expected);
  });

  test("shows a code the frontend does not know as it is", () => {
    expect(describeAlgorithm("catboost")).toBe("catboost");
    expect(describeGate("drift")).toBe("drift");
    expect(describeStage("uploading")).toBe("uploading");
  });

  test("names the ranking number by the kind of model", () => {
    expect(describeRanking("regression")).toBe("預測與實際淨 R 的等級相關 Spearman");
  });
});
