import { describe, expect, test } from "vitest";

import { TRAINING_OPTIONS } from "@/test/trainingFixtures";

import {
  buildTrainingRequest,
  describeParamRange,
  findAlgorithm,
  INITIAL_TRAINING_FORM_VALUES,
  listAlgorithms,
  MAX_SEED,
  paramField,
  selectAlgorithm,
  selectTask,
  validateTrainingForm,
  type TrainingFormValues,
} from "./trainingFormValues";

const DATASET_ID = "5d2f1c9a-7b3e-4a51-9c0d-2e8f6a4b1c77";

/** 填好必填欄位的分類模型；其餘欄位留白。 */
const VALID: TrainingFormValues = {
  ...INITIAL_TRAINING_FORM_VALUES,
  name: "setup-outcome-rf",
  datasetVersionId: DATASET_ID,
  task: "classification",
  algorithm: "random_forest",
};

function validate(patch: Partial<TrainingFormValues>) {
  return validateTrainingForm({ ...VALID, ...patch }, TRAINING_OPTIONS);
}

describe("INITIAL_TRAINING_FORM_VALUES", () => {
  test("preselects nothing the user has to decide", () => {
    const { name, datasetVersionId, task, algorithm, params, seed } = INITIAL_TRAINING_FORM_VALUES;

    expect([name, datasetVersionId, task, algorithm, seed]).toEqual(["", "", "", "", ""]);
    expect(params).toEqual({});
  });

  test("starts with sample weights on, like the backend default", () => {
    expect(INITIAL_TRAINING_FORM_VALUES.useSampleWeight).toBe(true);
  });
});

describe("listAlgorithms", () => {
  test("lists only the algorithms that support the chosen task", () => {
    const names = listAlgorithms(TRAINING_OPTIONS, "regression").map(({ name }) => name);

    expect(names).toEqual(["random_forest", "xgboost"]);
  });

  test("keeps algorithms that are not installed, so the reason can be shown", () => {
    const xgboost = listAlgorithms(TRAINING_OPTIONS, "classification").find(
      ({ name }) => name === "xgboost",
    );

    expect(xgboost?.is_available).toBe(false);
  });

  test("lists nothing before a task is chosen", () => {
    expect(listAlgorithms(TRAINING_OPTIONS, "")).toEqual([]);
  });
});

describe("findAlgorithm", () => {
  test("finds the chosen algorithm among those of the chosen task", () => {
    expect(findAlgorithm(TRAINING_OPTIONS, VALID)?.name).toBe("random_forest");
  });

  test("finds nothing when the algorithm does not support the task", () => {
    const values = { ...VALID, task: "regression", algorithm: "logistic_regression" } as const;

    expect(findAlgorithm(TRAINING_OPTIONS, values)).toBeNull();
  });
});

describe("selectTask", () => {
  test("clears everything that depends on the task", () => {
    const filled: TrainingFormValues = {
      ...VALID,
      params: { n_estimators: "500" },
      calibration: "isotonic",
      classWeight: "balanced",
    };

    const next = selectTask(filled, "regression");

    expect(next).toMatchObject({
      task: "regression",
      algorithm: "",
      params: {},
      calibration: "",
      classWeight: "",
      name: "setup-outcome-rf",
      datasetVersionId: DATASET_ID,
    });
    expect(filled.task).toBe("classification");
  });

  test("keeps the form as it is when the same task is chosen again", () => {
    expect(selectTask(VALID, "classification")).toBe(VALID);
  });
});

describe("selectAlgorithm", () => {
  test("drops the hyperparameters typed for the previous algorithm", () => {
    const next = selectAlgorithm({ ...VALID, params: { n_estimators: "500" } }, "xgboost");

    expect(next).toMatchObject({ algorithm: "xgboost", params: {} });
  });
});

describe("describeParamRange", () => {
  test("states the backend default and the allowed range of an integer", () => {
    const [nEstimators] = TRAINING_OPTIONS.algorithms[1].params;

    expect(describeParamRange(nEstimators)).toBe(
      "留白使用後端的預設值 300（可填 10 到 2,000 的整數）。",
    );
  });

  test("calls a non-integer parameter a number", () => {
    const [alpha] = TRAINING_OPTIONS.algorithms[0].params;

    expect(describeParamRange(alpha)).toBe(
      "留白使用後端的預設值 1（可填 0.0001 到 10,000 的數值）。",
    );
  });
});

describe("validateTrainingForm", () => {
  test("accepts a form with only the required fields filled in", () => {
    expect(validate({})).toEqual({});
  });

  test("asks for every required field of an empty form", () => {
    expect(validateTrainingForm(INITIAL_TRAINING_FORM_VALUES, TRAINING_OPTIONS)).toEqual({
      name: "請輸入模型名稱。",
      dataset: "請選擇資料集版本。",
      task: "請選擇模型的種類。",
      algorithm: "請選擇演算法。",
    });
  });

  test.each(["-leading-dash", "has space", "中文名稱", "a".repeat(65)])(
    "rejects the name %s",
    (name) => {
      expect(validate({ name }).name).toContain("名稱只能使用英文字母");
    },
  );

  test("rejects an algorithm that is not installed", () => {
    expect(validate({ algorithm: "xgboost" }).algorithm).toBe(
      "這個演算法目前不能使用：這個環境沒有安裝 xgboost",
    );
  });

  test("rejects an algorithm that does not support the task", () => {
    expect(validate({ task: "regression", algorithm: "logistic_regression" }).algorithm).toBe(
      "請選擇演算法。",
    );
  });

  test.each([
    ["below the minimum", "9"],
    ["above the maximum", "2001"],
    ["not an integer", "300.5"],
    ["not a number", "many"],
  ])("rejects a hyperparameter that is %s", (_label, text) => {
    const errors = validate({ params: { n_estimators: text } });

    expect(errors[paramField("n_estimators")]).toBe(
      "請輸入 10 到 2,000 之間的整數，或留白使用預設值。",
    );
  });

  test("accepts hyperparameters at the edges of their range", () => {
    expect(validate({ params: { n_estimators: "10", max_features: "1" } })).toEqual({});
  });

  test("accepts a decimal for a number parameter", () => {
    expect(validate({ params: { max_features: "0.25" } })).toEqual({});
  });

  test("ignores text left over for a parameter the algorithm does not have", () => {
    expect(validate({ params: { max_depth: "999" } })).toEqual({});
  });

  test.each(["-1", "1.5", "abc", String(MAX_SEED + 1)])("rejects the seed %s", (seed) => {
    expect(validate({ seed }).seed).toBe(
      "請輸入 0 到 2,147,483,647 之間的整數，或留白使用預設值。",
    );
  });

  test("accepts a seed at the edges of its range", () => {
    expect(validate({ seed: "0" })).toEqual({});
    expect(validate({ seed: String(MAX_SEED) })).toEqual({});
  });
});

describe("buildTrainingRequest", () => {
  test("sends only what the user filled in, leaving the rest to the backend defaults", () => {
    expect(buildTrainingRequest(VALID, TRAINING_OPTIONS)).toEqual({
      name: "setup-outcome-rf",
      dataset_version_id: DATASET_ID,
      spec: { task: "classification", algorithm: "random_forest", use_sample_weight: true },
    });
  });

  test("sends every setting of a fully specified classification model", () => {
    const values: TrainingFormValues = {
      ...VALID,
      name: "  setup-outcome-rf  ",
      params: { n_estimators: "500", max_features: " " },
      calibration: "isotonic",
      classWeight: "balanced",
      useSampleWeight: false,
      seed: "7",
    };

    expect(buildTrainingRequest(values, TRAINING_OPTIONS)).toEqual({
      name: "setup-outcome-rf",
      dataset_version_id: DATASET_ID,
      spec: {
        task: "classification",
        algorithm: "random_forest",
        params: { n_estimators: 500 },
        calibration: "isotonic",
        class_weight: "balanced",
        use_sample_weight: false,
        seed: 7,
      },
    });
  });

  test("never sends calibration or class weight for a regression model", () => {
    const values: TrainingFormValues = {
      ...VALID,
      task: "regression",
      calibration: "sigmoid",
      classWeight: "balanced",
    };

    expect(buildTrainingRequest(values, TRAINING_OPTIONS).spec).toEqual({
      task: "regression",
      algorithm: "random_forest",
      use_sample_weight: true,
    });
  });

  test("does not send text typed for a parameter of another algorithm", () => {
    const values = { ...VALID, params: { max_depth: "4" } };

    expect(buildTrainingRequest(values, TRAINING_OPTIONS).spec.params).toBeUndefined();
  });

  test("refuses to build a request without a task", () => {
    expect(() => buildTrainingRequest({ ...VALID, task: "" }, TRAINING_OPTIONS)).toThrow(
      "沒有選擇模型的種類",
    );
  });
});
