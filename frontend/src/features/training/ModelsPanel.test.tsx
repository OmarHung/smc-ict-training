// @vitest-environment happy-dom
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test, vi } from "vitest";

import type { ResourceView } from "@/lib/resourceView";
import { BACKEND_UNREACHABLE } from "@/test/fixtures";
import {
  ACTIVE_MODEL,
  CLASSIFICATION_MODEL,
  CLASSIFICATION_MODEL_ID,
  MODELS,
  REGRESSION_MODEL,
  TRAINING_OPTIONS,
} from "@/test/trainingFixtures";
import type { Model, TrainingOptions, TrainingTask } from "@/types/training";

import { ModelsPanel } from "./ModelsPanel";

type ModelsView = ResourceView<readonly Model[]>;

type PanelOptions = {
  view?: ModelsView;
  activeView?: ModelsView;
  options?: TrainingOptions | null;
  taskFilter?: TrainingTask | "";
  selectedId?: string | null;
  onTaskFilterChange?: (task: TrainingTask | "") => void;
  onSelect?: (modelId: string) => void;
  onRetry?: () => void;
  onRetryActive?: () => void;
};

const UNAVAILABLE = { kind: "error", error: BACKEND_UNREACHABLE, lastSuccessAt: null } as const;

function ready(models: readonly Model[]): ModelsView {
  return { kind: "ready", data: models, refreshError: null };
}

function renderPanel({
  view = ready(MODELS),
  activeView = ready([]),
  options = TRAINING_OPTIONS,
  taskFilter = "",
  selectedId = null,
  onTaskFilterChange = vi.fn(),
  onSelect = vi.fn(),
  onRetry = vi.fn(),
  onRetryActive = vi.fn(),
}: PanelOptions = {}) {
  render(
    <ModelsPanel
      activeView={activeView}
      onRetry={onRetry}
      onRetryActive={onRetryActive}
      onSelect={onSelect}
      onTaskFilterChange={onTaskFilterChange}
      options={options}
      selectedId={selectedId}
      taskFilter={taskFilter}
      view={view}
    />,
  );
}

function cellsOf(name: string): (string | null)[] {
  const row = screen.getByText(name).closest("tr");
  if (row === null) {
    throw new Error(`找不到 ${name} 的那一列`);
  }
  return within(row)
    .getAllByRole("cell")
    .map((cell) => cell.textContent);
}

describe("ModelsPanel", () => {
  test("puts the conclusions before the numbers they come from", () => {
    renderPanel();

    const headers = screen.getAllByRole("columnheader").map((header) => header.textContent);
    expect(headers).toEqual([
      "模型",
      "資料集",
      "與基準比較",
      "啟用檢查（登錄當下）",
      "使用中",
      "測試集樣本數",
      "模型的損失",
      "基準的損失",
      "改善（95% 區間）",
      "ECE",
      "排序能力",
      "明細",
    ]);
  });

  test("shows the test-set numbers of a classification model exactly as the backend reported them", () => {
    renderPanel({ view: ready([CLASSIFICATION_MODEL]) });

    expect(cellsOf("setup-outcome-rf v1")).toEqual([
      "setup-outcome-rf v1分類 Classification · Random Forest",
      "btc-eth-2026 v2",
      "沒有比基準好",
      "未通過",
      "未使用",
      "172樣本太少",
      "0.7201Log Loss",
      "0.7529",
      "+0.0328（-0.0066 ～ +0.0831）",
      "0.1088",
      "0.5276停利的 ROC AUC",
      "檢視",
    ]);
  });

  test("shows a dash for the calibration error of a regression model, which has none", () => {
    renderPanel({ view: ready([REGRESSION_MODEL]) });

    const cells = cellsOf("expected-r-rf v1");
    expect(cells[6]).toBe("2.0947平方誤差 Squared Error");
    expect(cells[9]).toBe("—");
    expect(cells[10]).toBe("0.4523預測與實際淨 R 的等級相關 Spearman");
  });

  test("says a model beats the baseline only when the backend says so, and marks the one in use", () => {
    renderPanel({ view: ready([ACTIVE_MODEL]) });

    const cells = cellsOf("setup-outcome-lr v3");
    expect(cells.slice(2, 5)).toEqual(["比基準好", "通過", "使用中"]);
    expect(cells[5]).toBe("412");
  });

  test("does not flag the sample count while the activation threshold is unknown", () => {
    renderPanel({ view: ready([CLASSIFICATION_MODEL]), options: null });

    expect(cellsOf("setup-outcome-rf v1")[5]).toBe("172");
  });

  test("shows dashes instead of numbers for a model without test-set results", () => {
    renderPanel({ view: ready([{ ...CLASSIFICATION_MODEL, headline: null }]) });

    expect(cellsOf("setup-outcome-rf v1").slice(5, 11)).toEqual(["—", "—", "—", "—", "—", "—"]);
  });

  test("explains how to read the improvement and that beating the baseline is not profit", () => {
    renderPanel();

    expect(screen.getByText(/區間包含 0 就是沒有證據顯示模型比基準好/)).toBeTruthy();
    expect(screen.getByText(/不代表可以獲利/)).toBeTruthy();
  });

  test("says which model is in use for each task, and that a task has none", () => {
    renderPanel({ activeView: ready([ACTIVE_MODEL]) });

    const slots = within(screen.getByRole("list", { name: "使用中的模型" })).getAllByRole(
      "listitem",
    );
    expect(slots.map((slot) => slot.textContent)).toEqual([
      "分類 Classificationsetup-outcome-lr v3啟用於 2026-12-26 02:00:00 UTC檢視",
      "迴歸 Regression沒有使用中的模型",
    ]);
  });

  test("opens the model in use from the summary", async () => {
    const user = userEvent.setup();
    const onSelect = vi.fn();
    renderPanel({ activeView: ready([ACTIVE_MODEL]), view: ready([]), onSelect });

    await user.click(screen.getByRole("button", { name: "檢視" }));

    expect(onSelect).toHaveBeenCalledWith(ACTIVE_MODEL.id);
  });

  test("says the gate column is the result at registration and that activation checks again", () => {
    renderPanel();

    expect(
      screen.getByText(/「啟用檢查」是模型登錄當下的結果；啟用時後端會再檢查一次/),
    ).toBeTruthy();
  });

  test("says the models in use could not be refreshed while it keeps showing the earlier ones", () => {
    renderPanel({
      activeView: { kind: "ready", data: [ACTIVE_MODEL], refreshError: BACKEND_UNREACHABLE },
    });

    expect(screen.getByRole("list", { name: "使用中的模型" })).toBeTruthy();
    expect(
      screen
        .getAllByRole("status")
        .map((status) => status.textContent)
        .includes("無法更新使用中的模型，顯示的是先前取得的資料 (BACKEND_UNREACHABLE)"),
    ).toBe(true);
  });

  test("says the models in use are loading, or could not be loaded, without guessing", async () => {
    const user = userEvent.setup();
    const onRetryActive = vi.fn();
    renderPanel({ activeView: UNAVAILABLE, onRetryActive });

    await user.click(screen.getByRole("button", { name: "重試" }));

    expect(screen.getByRole("status").textContent).toBe(
      "無法取得使用中的模型 (BACKEND_UNREACHABLE)",
    );
    expect(screen.queryByRole("list", { name: "使用中的模型" })).toBeNull();
    expect(onRetryActive).toHaveBeenCalledOnce();
  });

  test("says the models in use are still loading", () => {
    renderPanel({ activeView: { kind: "loading" } });

    expect(screen.getByRole("status").textContent).toBe("正在讀取使用中的模型…");
  });

  test("reports the chosen task filter", async () => {
    const user = userEvent.setup();
    const onTaskFilterChange = vi.fn();
    renderPanel({ onTaskFilterChange });

    await user.selectOptions(screen.getByLabelText("模型的種類"), "regression");

    expect(onTaskFilterChange).toHaveBeenCalledWith("regression");
  });

  test("reports the model chosen for the detail view and marks the one being viewed", async () => {
    const user = userEvent.setup();
    const onSelect = vi.fn();
    renderPanel({ selectedId: CLASSIFICATION_MODEL_ID, onSelect });

    await user.click(screen.getByRole("button", { name: "檢視" }));

    expect(onSelect).toHaveBeenCalledWith(REGRESSION_MODEL.id);
    expect(screen.getByRole("button", { name: "檢視中" }).getAttribute("aria-pressed")).toBe("true");
  });

  test("keeps the filter available and offers a retry when the list cannot be loaded", async () => {
    const user = userEvent.setup();
    const onRetry = vi.fn();
    renderPanel({ view: UNAVAILABLE, onRetry });

    await user.click(screen.getByRole("button", { name: "重試" }));

    expect(screen.getByText("無法取得模型清單")).toBeTruthy();
    expect(screen.getByLabelText("模型的種類")).toBeTruthy();
    expect(onRetry).toHaveBeenCalledOnce();
  });

  test("shows placeholders and no numbers while loading", () => {
    renderPanel({ view: { kind: "loading" } });

    expect(screen.queryByText("沒有比基準好")).toBeNull();
    expect(screen.getByRole("region", { name: "模型版本 Models" }).getAttribute("aria-busy")).toBe(
      "true",
    );
  });

  test.each([
    ["", "還沒有任何模型。訓練工作完成之後，模型會出現在這裡。"],
    ["regression", "沒有這一種模型。"],
  ] as const)("says so when the list is empty (filter: %s)", (taskFilter, message) => {
    renderPanel({ view: ready([]), taskFilter });

    expect(screen.getByText(message)).toBeTruthy();
  });

  test("says the numbers were not refreshed when the last refresh failed", () => {
    renderPanel({ view: { kind: "ready", data: MODELS, refreshError: BACKEND_UNREACHABLE } });

    expect(screen.getByText(/無法更新，顯示的是先前取得的資料/)).toBeTruthy();
  });

  test("shows how many models are listed", () => {
    renderPanel();

    expect(screen.getByText(/個模型/).textContent).toBe("最近 2 個模型");
  });

  test("folds the older models away until asked for", async () => {
    const user = userEvent.setup();
    const many = Array.from({ length: 12 }, (_, index) => ({
      ...MODELS[1],
      id: `model-${index}`,
      version: index + 1,
    }));
    renderPanel({ view: ready(many) });
    expect(screen.getAllByRole("button", { name: "檢視" })).toHaveLength(10);

    await user.click(screen.getByRole("button", { name: "顯示全部 12 筆" }));

    expect(screen.getAllByRole("button", { name: "檢視" })).toHaveLength(12);
  });
});
