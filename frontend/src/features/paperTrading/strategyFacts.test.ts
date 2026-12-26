import { describe, expect, test } from "vitest";

import { MODEL_ID, RUNNING_DETAIL, UNGATED_MODEL_DETAIL } from "@/test/paperFixtures";

import { listModelFacts, listStrategyFacts, listUnknownModelFacts } from "./strategyFacts";

describe("listStrategyFacts", () => {
  test("lists the strategy, its version, its fingerprint and every module version", () => {
    expect(listStrategyFacts(RUNNING_DETAIL.strategy)).toEqual([
      { label: "策略名稱 Active Strategy", value: "paper-silver-bullet" },
      { label: "版本 version", value: "2" },
      {
        label: "設定指紋 fingerprint",
        value: "5f2c9d1e8b7a6c5d4e3f2a1b0c9d8e7f6a5b4c3d2e1f0a9b8c7d6e5f4a3b2c1d",
      },
      { label: "策略版本編號 version_id", value: "0f6d2b1a-7c3e-4d5f-8a9b-1c2d3e4f5a66" },
      { label: "規則引擎 rule_version", value: "1.4.0" },
      { label: "Setup 引擎 setup_version", value: "1.2.0" },
      { label: "特徵 feature_version", value: "1.1.0" },
      { label: "撮合引擎 engine_version", value: "1.1.0" },
    ]);
  });
});

describe("listModelFacts", () => {
  test("lists the model, its threshold and that it did not pass the activation gates", () => {
    const { model, strategy } = UNGATED_MODEL_DETAIL;

    expect(listModelFacts(model!, strategy.threshold)).toEqual([
      { label: "模型名稱 Active Model", value: "win-lgbm" },
      { label: "模型版本", value: "3" },
      { label: "任務 task", value: "classification" },
      { label: "演算法 algorithm", value: "lightgbm" },
      { label: "分數門檻 threshold", value: "0.5500" },
      { label: "啟用門檻 passed_gates", value: "沒有通過" },
      { label: "模型編號", value: MODEL_ID },
    ]);
  });

  test("says a model passed the gates only when the backend says so", () => {
    const facts = listModelFacts({ ...UNGATED_MODEL_DETAIL.model!, passed_gates: true }, null);

    expect(facts).toContainEqual({ label: "啟用門檻 passed_gates", value: "通過" });
    expect(facts).toContainEqual({ label: "分數門檻 threshold", value: "—" });
  });
});

describe("listUnknownModelFacts", () => {
  test("shows only the id and threshold when the backend did not describe the model", () => {
    expect(listUnknownModelFacts(UNGATED_MODEL_DETAIL.strategy)).toEqual([
      { label: "模型編號 model_id", value: MODEL_ID },
      { label: "分數門檻 threshold", value: "0.5500" },
    ]);
  });

  test("shows dashes for a strategy without a model", () => {
    expect(listUnknownModelFacts(RUNNING_DETAIL.strategy)).toEqual([
      { label: "模型編號 model_id", value: "—" },
      { label: "分數門檻 threshold", value: "—" },
    ]);
  });
});
