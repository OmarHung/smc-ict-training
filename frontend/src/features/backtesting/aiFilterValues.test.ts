import { describe, expect, test } from "vitest";

import {
  ACTIVE_MODEL,
  CLASSIFICATION_MODEL,
  CLASSIFICATION_MODEL_ID,
  MODELS,
  REGRESSION_MODEL,
  REGRESSION_MODEL_ID,
} from "@/test/trainingFixtures";

import {
  addAiFilter,
  aiFilterModelField,
  aiFilterThresholdField,
  describeModelOption,
  describeThreshold,
  findModel,
  parseThreshold,
  removeAiFilter,
  updateAiFilter,
  validateAiFilters,
  type AiFilterValues,
} from "./aiFilterValues";

const MAX_FILTERS = 4;

const CLASSIFIER_ROW: AiFilterValues = {
  key: "1",
  modelId: CLASSIFICATION_MODEL_ID,
  threshold: "0.55",
};
const REGRESSOR_ROW: AiFilterValues = { key: "2", modelId: REGRESSION_MODEL_ID, threshold: "0.2" };

describe("editing the AI filter rows", () => {
  test("adds an empty row without touching the existing list", () => {
    const filters: readonly AiFilterValues[] = [];

    const added = addAiFilter(filters);

    expect(added).toEqual([{ key: "1", modelId: "", threshold: "" }]);
    expect(filters).toEqual([]);
  });

  test("never reuses the key of a row after one in the middle is removed", () => {
    const three = addAiFilter(addAiFilter(addAiFilter([])));

    const afterRemoval = addAiFilter(removeAiFilter(three, "2"));

    expect(afterRemoval.map((filter) => filter.key)).toEqual(["1", "3", "4"]);
  });

  test("removes only the row with the given key", () => {
    expect(removeAiFilter([CLASSIFIER_ROW, REGRESSOR_ROW], "1")).toEqual([REGRESSOR_ROW]);
  });

  test("changes only the row with the given key and leaves the original list alone", () => {
    const filters = [CLASSIFIER_ROW, REGRESSOR_ROW];

    const updated = updateAiFilter(filters, "2", { threshold: "0.5" });

    expect(updated).toEqual([CLASSIFIER_ROW, { ...REGRESSOR_ROW, threshold: "0.5" }]);
    expect(filters).toEqual([CLASSIFIER_ROW, REGRESSOR_ROW]);
  });

  test("names the model and threshold fields of a row", () => {
    expect(aiFilterModelField("3")).toBe("aiFilter.3.model");
    expect(aiFilterThresholdField("3")).toBe("aiFilter.3.threshold");
  });
});

describe("findModel", () => {
  test("finds the chosen model in the list", () => {
    expect(findModel(MODELS, REGRESSION_MODEL_ID)).toBe(REGRESSION_MODEL);
  });

  test("finds nothing when no model is chosen or it is no longer listed", () => {
    expect(findModel(MODELS, "")).toBeNull();
    expect(findModel(MODELS, ACTIVE_MODEL.id)).toBeNull();
  });
});

describe("describeModelOption", () => {
  test("names the model, its version and its kind", () => {
    expect(describeModelOption(ACTIVE_MODEL)).toBe("setup-outcome-lr v3 · 分類 Classification");
  });

  test("marks a model that did not pass the activation gates", () => {
    expect(describeModelOption(REGRESSION_MODEL)).toBe(
      "expected-r-rf v1 · 迴歸 Regression · 未通過啟用門檻",
    );
  });
});

describe("describeThreshold", () => {
  test("explains both meanings before a model is chosen", () => {
    expect(describeThreshold(null)).toBe(
      "先選模型：分類模型的門檻是校準後的停利機率下限（0 到 1），迴歸模型的門檻是預測淨 R 的下限。",
    );
  });

  test("says the threshold of a classifier is a calibrated take-profit probability", () => {
    expect(describeThreshold(CLASSIFICATION_MODEL)).toBe(
      "校準後的停利機率下限（0 到 1）：分數低於這個值、或算不出分數的 Setup 不交易。",
    );
  });

  test("says the threshold of a regressor is a predicted net R", () => {
    expect(describeThreshold(REGRESSION_MODEL)).toBe(
      "預測淨 R 的下限（-100 到 100）：分數低於這個值、或算不出分數的 Setup 不交易。",
    );
  });
});

describe("parseThreshold", () => {
  test("has no value for a blank or non-numeric threshold", () => {
    expect(parseThreshold("", CLASSIFICATION_MODEL)).toBeUndefined();
    expect(parseThreshold("  ", REGRESSION_MODEL)).toBeUndefined();
    expect(parseThreshold("high", REGRESSION_MODEL)).toBeUndefined();
  });

  test("has no value for hexadecimal or exponent notation", () => {
    expect(parseThreshold("0x1", CLASSIFICATION_MODEL)).toBeUndefined();
    expect(parseThreshold("1e-1", CLASSIFICATION_MODEL)).toBeUndefined();
    expect(parseThreshold("1e1", REGRESSION_MODEL)).toBeUndefined();
  });

  test("keeps a classifier threshold between 0 and 1", () => {
    expect(parseThreshold("0", CLASSIFICATION_MODEL)).toBe(0);
    expect(parseThreshold("1", CLASSIFICATION_MODEL)).toBe(1);
    expect(parseThreshold("1.01", CLASSIFICATION_MODEL)).toBeUndefined();
    expect(parseThreshold("-0.1", CLASSIFICATION_MODEL)).toBeUndefined();
  });

  test("keeps a regressor threshold between -100 and 100", () => {
    expect(parseThreshold("-100", REGRESSION_MODEL)).toBe(-100);
    expect(parseThreshold("1.5", REGRESSION_MODEL)).toBe(1.5);
    expect(parseThreshold("100.1", REGRESSION_MODEL)).toBeUndefined();
  });

  test("uses the widest range the backend accepts when the model is unknown", () => {
    expect(parseThreshold("-50", null)).toBe(-50);
    expect(parseThreshold("101", null)).toBeUndefined();
  });
});

describe("validateAiFilters", () => {
  test("accepts no filter at all, and rows that each have a model and a threshold in range", () => {
    expect(validateAiFilters([], MODELS, MAX_FILTERS)).toEqual({});
    expect(validateAiFilters([CLASSIFIER_ROW, REGRESSOR_ROW], MODELS, MAX_FILTERS)).toEqual({});
  });

  test("asks for a model and a threshold on an empty row", () => {
    const errors = validateAiFilters([{ key: "1", modelId: "", threshold: "" }], MODELS, MAX_FILTERS);

    expect(errors).toEqual({
      "aiFilter.1.model": "請選擇模型，或移除這一列。",
      "aiFilter.1.threshold": "請輸入門檻。",
    });
  });

  test("asks every empty row for a model instead of calling them duplicates", () => {
    const rows = addAiFilter(addAiFilter([]));

    const errors = validateAiFilters(rows, MODELS, MAX_FILTERS);

    expect(errors["aiFilter.1.model"]).toBe("請選擇模型，或移除這一列。");
    expect(errors["aiFilter.2.model"]).toBe("請選擇模型，或移除這一列。");
  });

  test("refuses the same model on a second row", () => {
    const errors = validateAiFilters(
      [CLASSIFIER_ROW, { ...CLASSIFIER_ROW, key: "2" }],
      MODELS,
      MAX_FILTERS,
    );

    expect(errors).toEqual({
      "aiFilter.2.model": "這個模型已經在另一列選過了：同一個模型只能用一次。",
    });
  });

  test("explains what a classifier threshold is when it is outside 0 to 1", () => {
    const errors = validateAiFilters([{ ...CLASSIFIER_ROW, threshold: "1.5" }], MODELS, MAX_FILTERS);

    expect(errors).toEqual({
      "aiFilter.1.threshold":
        "分類模型的門檻是校準後的停利機率下限，請輸入 0 到 1 之間的數值。",
    });
  });

  test("explains what a regressor threshold is when it is outside -100 to 100", () => {
    const errors = validateAiFilters([{ ...REGRESSOR_ROW, threshold: "150" }], MODELS, MAX_FILTERS);

    expect(errors).toEqual({
      "aiFilter.2.threshold": "迴歸模型的門檻是預測淨 R 的下限，請輸入 -100 到 100 之間的數值。",
    });
  });

  test("asks to choose again when the chosen model is not in the list, and still checks the threshold", () => {
    const errors = validateAiFilters([{ ...CLASSIFIER_ROW, threshold: "abc" }], [], MAX_FILTERS);

    expect(errors).toEqual({
      "aiFilter.1.model": "請選擇模型，或移除這一列。",
      "aiFilter.1.threshold": "請輸入 -100 到 100 之間的數值。",
    });
  });

  test("refuses more filters than the backend allows", () => {
    const errors = validateAiFilters([CLASSIFIER_ROW, REGRESSOR_ROW], MODELS, 1);

    expect(errors).toEqual({ aiFilters: "AI 過濾最多 1 個。" });
  });
});
