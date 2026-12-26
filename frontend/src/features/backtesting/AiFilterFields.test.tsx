// @vitest-environment happy-dom
import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test, vi } from "vitest";

import type { ResourceView } from "@/lib/resourceView";
import { BACKEND_UNREACHABLE } from "@/test/fixtures";
import {
  ACTIVE_MODEL,
  CLASSIFICATION_MODEL_ID,
  MODELS,
  REGRESSION_MODEL_ID,
} from "@/test/trainingFixtures";
import type { Model } from "@/types/training";

import { AiFilterFields } from "./AiFilterFields";
import type { AiFilterErrors, AiFilterValues } from "./aiFilterValues";

type ModelsView = ResourceView<readonly Model[]>;

const READY: ModelsView = { kind: "ready", data: MODELS, refreshError: null };
const UNAVAILABLE: ModelsView = { kind: "error", error: BACKEND_UNREACHABLE, lastSuccessAt: null };
const MAX_FILTERS = 4;

const EMPTY_ROW: AiFilterValues = { key: "1", modelId: "", threshold: "" };
const CLASSIFIER_ROW: AiFilterValues = {
  key: "1",
  modelId: CLASSIFICATION_MODEL_ID,
  threshold: "0.55",
};
const REGRESSOR_ROW: AiFilterValues = { key: "5", modelId: REGRESSION_MODEL_ID, threshold: "0.2" };

type FieldsOptions = {
  filters?: readonly AiFilterValues[];
  modelsView?: ModelsView;
  maxFilters?: number;
  errors?: AiFilterErrors;
  onAdd?: () => void;
  onRemove?: (key: string) => void;
  onChange?: (key: string, patch: Partial<AiFilterValues>) => void;
  onRetryModels?: () => void;
};

function renderFields({
  filters = [],
  modelsView = READY,
  maxFilters = MAX_FILTERS,
  errors = {},
  onAdd = vi.fn(),
  onRemove = vi.fn(),
  onChange = vi.fn(),
  onRetryModels = vi.fn(),
}: FieldsOptions = {}) {
  render(
    <AiFilterFields
      errors={errors}
      filters={filters}
      maxFilters={maxFilters}
      modelsView={modelsView}
      onAdd={onAdd}
      onChange={onChange}
      onRemove={onRemove}
      onRetryModels={onRetryModels}
    />,
  );
}

function group() {
  return within(screen.getByRole("group", { name: "AI 過濾（選填）" }));
}

describe("AiFilterFields", () => {
  test("starts without any filter and explains what a filter does and how many are allowed", () => {
    renderFields();

    expect(group().queryByRole("combobox")).toBeNull();
    expect(
      group().getByText(
        "每個模型各自加上門檻、各自與純規則策略比較（最多 4 個）。模型的分數只是多一道門檻：分數低於門檻、或算不出分數的 Setup 不交易。模型只能用在它訓練時的那一種輸入上，不符合時後端會拒絕這個回測。",
      ),
    ).toBeTruthy();
  });

  test("asks for a new row when the add button is pressed", async () => {
    const user = userEvent.setup();
    const onAdd = vi.fn();
    renderFields({ onAdd });

    await user.click(screen.getByRole("button", { name: "新增 AI 過濾" }));

    expect(onAdd).toHaveBeenCalledOnce();
  });

  test("lists the models the backend has, naming version, kind and a failed activation gate", () => {
    renderFields({
      filters: [EMPTY_ROW],
      modelsView: { kind: "ready", data: [...MODELS, ACTIVE_MODEL], refreshError: null },
    });

    const options = within(screen.getByLabelText("AI 過濾 1 的模型")).getAllByRole("option");
    expect(options.map((option) => option.textContent)).toEqual([
      "請選擇模型",
      "expected-r-rf v1 · 迴歸 Regression · 未通過啟用門檻",
      "setup-outcome-rf v1 · 分類 Classification · 未通過啟用門檻",
      "setup-outcome-lr v3 · 分類 Classification",
    ]);
  });

  test("explains both meanings of the threshold until a model is chosen", () => {
    renderFields({ filters: [EMPTY_ROW] });

    expect(
      screen.getByText(
        "先選模型：分類模型的門檻是校準後的停利機率下限（0 到 1），迴歸模型的門檻是預測淨 R 的下限。",
      ),
    ).toBeTruthy();
  });

  test("explains the threshold of each row by the kind of its model", () => {
    renderFields({ filters: [CLASSIFIER_ROW, REGRESSOR_ROW] });

    expect(screen.getByLabelText<HTMLSelectElement>("AI 過濾 1 的模型").value).toBe(
      CLASSIFICATION_MODEL_ID,
    );
    expect(screen.getByLabelText<HTMLInputElement>("AI 過濾 2 的門檻").value).toBe("0.2");
    expect(
      screen.getByText(
        "校準後的停利機率下限（0 到 1）：分數低於這個值、或算不出分數的 Setup 不交易。",
      ),
    ).toBeTruthy();
    expect(
      screen.getByText(
        "預測淨 R 的下限（-100 到 100）：分數低於這個值、或算不出分數的 Setup 不交易。",
      ),
    ).toBeTruthy();
  });

  test("reports the model and the threshold that were set on a row", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    renderFields({ filters: [CLASSIFIER_ROW, REGRESSOR_ROW], onChange });

    await user.selectOptions(screen.getByLabelText("AI 過濾 1 的模型"), REGRESSION_MODEL_ID);
    fireEvent.change(screen.getByLabelText("AI 過濾 2 的門檻"), { target: { value: "0.5" } });

    expect(onChange.mock.calls).toEqual([
      ["1", { modelId: REGRESSION_MODEL_ID }],
      ["5", { threshold: "0.5" }],
    ]);
  });

  test("asks to remove the row whose remove button was pressed", async () => {
    const user = userEvent.setup();
    const onRemove = vi.fn();
    renderFields({ filters: [CLASSIFIER_ROW, REGRESSOR_ROW], onRemove });

    await user.click(screen.getByRole("button", { name: "移除 AI 過濾 2" }));

    expect(onRemove).toHaveBeenCalledExactlyOnceWith("5");
  });

  test("stops offering another row once the backend's maximum is reached", () => {
    renderFields({ filters: [CLASSIFIER_ROW, REGRESSOR_ROW], maxFilters: 2 });

    const button = screen.getByRole<HTMLButtonElement>("button", { name: "已達上限（最多 2 個）" });
    expect(button.disabled).toBe(true);
    expect(screen.queryByRole("button", { name: "新增 AI 過濾" })).toBeNull();
  });

  test("shows the errors of a row and of the whole list", () => {
    renderFields({
      filters: [CLASSIFIER_ROW],
      errors: {
        aiFilters: "AI 過濾最多 4 個。",
        "aiFilter.1.model": "這個模型已經在另一列選過了：同一個模型只能用一次。",
        "aiFilter.1.threshold": "請輸入門檻。",
      },
    });

    const alerts = screen.getAllByRole("alert").map((alert) => alert.textContent);
    expect(alerts).toEqual([
      "這個模型已經在另一列選過了：同一個模型只能用一次。",
      "請輸入門檻。",
      "AI 過濾最多 4 個。",
    ]);
  });

  test("shows a row as not chosen when its model is no longer in the list", () => {
    renderFields({ filters: [{ ...CLASSIFIER_ROW, modelId: ACTIVE_MODEL.id }] });

    expect(screen.getByLabelText<HTMLSelectElement>("AI 過濾 1 的模型").value).toBe("");
  });

  test("says the models are being read and offers no row until they arrive", () => {
    renderFields({ modelsView: { kind: "loading" } });

    expect(screen.getByRole("status").textContent).toBe("正在讀取模型清單…");
    expect(screen.queryByRole("button", { name: "新增 AI 過濾" })).toBeNull();
  });

  test("says the models could not be loaded and offers a retry instead of made-up options", async () => {
    const user = userEvent.setup();
    const onRetryModels = vi.fn();
    renderFields({ modelsView: UNAVAILABLE, onRetryModels });

    await user.click(screen.getByRole("button", { name: "重試" }));

    expect(screen.getByRole("status").textContent).toBe("無法載入模型清單 (BACKEND_UNREACHABLE)");
    expect(screen.queryByRole("button", { name: "新增 AI 過濾" })).toBeNull();
    expect(onRetryModels).toHaveBeenCalledOnce();
  });

  test("says so when no model has been trained yet", () => {
    renderFields({ modelsView: { kind: "ready", data: [], refreshError: null } });

    expect(
      screen.getByText("還沒有任何模型：先在模型訓練頁訓練一個，才能加上 AI 過濾。"),
    ).toBeTruthy();
    expect(screen.queryByRole("button", { name: "新增 AI 過濾" })).toBeNull();
  });
});
