// @vitest-environment happy-dom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test, vi } from "vitest";

import type { ResourceView } from "@/lib/resourceView";
import { errorResponse } from "@/test/analysisFixtures";
import { BUILT_VERSION, DATASET_VERSIONS, PENDING_VERSION } from "@/test/datasetFixtures";
import { BACKEND_UNREACHABLE } from "@/test/fixtures";
import { renderWithProviders } from "@/test/renderWithProviders";
import { stubBackend, successResponse } from "@/test/stubBackend";
import { PENDING_JOB, TRAINING_OPTIONS, TRAINING_PATHS } from "@/test/trainingFixtures";
import type { DatasetVersion } from "@/types/dataset";
import type { TrainingOptions } from "@/types/training";

import { TrainingForm } from "./TrainingForm";

const OPTIONS: ResourceView<TrainingOptions> = {
  kind: "ready",
  data: TRAINING_OPTIONS,
  refreshError: null,
};
const DATASETS: ResourceView<readonly DatasetVersion[]> = {
  kind: "ready",
  data: [...DATASET_VERSIONS, PENDING_VERSION],
  refreshError: null,
};
const UNAVAILABLE = { kind: "error", error: BACKEND_UNREACHABLE, lastSuccessAt: null } as const;

const DATASET_LABEL = "資料集版本";

type FormOptions = {
  options?: ResourceView<TrainingOptions>;
  datasets?: ResourceView<readonly DatasetVersion[]>;
  onRetryOptions?: () => void;
  onRetryDatasets?: () => void;
};

function renderForm({
  options = OPTIONS,
  datasets = DATASETS,
  onRetryOptions = vi.fn(),
  onRetryDatasets = vi.fn(),
}: FormOptions = {}) {
  renderWithProviders(
    <TrainingForm
      datasetsView={datasets}
      onRetryDatasets={onRetryDatasets}
      onRetryOptions={onRetryOptions}
      optionsView={options}
    />,
  );
}

function sentBodies(fetchMock: ReturnType<typeof stubBackend>): unknown[] {
  return fetchMock.mock.calls
    .filter(([path]) => path === TRAINING_PATHS.jobs)
    .map(([, init]) => JSON.parse(String(init?.body)));
}

function type(label: string, value: string) {
  fireEvent.change(screen.getByLabelText(label), { target: { value } });
}

type User = ReturnType<typeof userEvent.setup>;

/** 填好可以送出的最小內容：名稱、資料集、分類、Random Forest。 */
async function fillMinimal(user: User, task = "分類 Classification") {
  type("模型名稱", "setup-outcome-rf");
  await user.selectOptions(screen.getByLabelText(DATASET_LABEL), BUILT_VERSION.id);
  await user.click(screen.getByRole("radio", { name: task }));
  await user.click(screen.getByRole("radio", { name: "Random Forest" }));
}

function submitButton(): HTMLButtonElement {
  return screen.getByRole<HTMLButtonElement>("button", { name: /開始訓練|送出中/ });
}

function alerts(): (string | null)[] {
  return screen.getAllByRole("alert").map((alert) => alert.textContent);
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("TrainingForm", () => {
  test("shows no form and no options while the options are loading", () => {
    renderForm({ options: { kind: "loading" } });

    expect(screen.getByRole("status").textContent).toBe("正在讀取可以選的演算法與超參數…");
    expect(screen.queryByRole("button", { name: "開始訓練" })).toBeNull();
    expect(screen.queryByRole("radio")).toBeNull();
  });

  test("says the options could not be loaded and offers a retry instead of a form", async () => {
    const user = userEvent.setup();
    const onRetryOptions = vi.fn();
    renderForm({ options: UNAVAILABLE, onRetryOptions });

    await user.click(screen.getByRole("button", { name: "重試" }));

    expect(screen.getByText("無法取得訓練的選項")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "開始訓練" })).toBeNull();
    expect(onRetryOptions).toHaveBeenCalledOnce();
  });

  test("starts with nothing chosen", () => {
    renderForm();

    expect(screen.getByLabelText<HTMLInputElement>("模型名稱").value).toBe("");
    expect(screen.getByLabelText<HTMLSelectElement>(DATASET_LABEL).value).toBe("");
    expect(screen.getAllByRole<HTMLInputElement>("radio").some((radio) => radio.checked)).toBe(
      false,
    );
  });

  test("offers only the dataset versions that have been built", () => {
    renderForm();

    const options = within(screen.getByLabelText(DATASET_LABEL)).getAllByRole("option");
    expect(options.map((option) => option.textContent)).toEqual([
      "請選擇",
      `${BUILT_VERSION.name} v${BUILT_VERSION.version} · ${BUILT_VERSION.sample_count.toLocaleString("en-US")} 筆樣本`,
    ]);
  });

  test("says so when no dataset version has been built yet", () => {
    renderForm({ datasets: { kind: "ready", data: [PENDING_VERSION], refreshError: null } });

    expect(screen.getByText("還沒有建好的資料集版本。請先到資料集頁建立一個。")).toBeTruthy();
    expect(screen.queryByLabelText(DATASET_LABEL)).toBeNull();
  });

  test("says the dataset versions could not be loaded and offers a retry", async () => {
    const user = userEvent.setup();
    const onRetryDatasets = vi.fn();
    renderForm({ datasets: UNAVAILABLE, onRetryDatasets });

    await user.click(screen.getByRole("button", { name: "重試" }));

    expect(screen.getByRole("status").textContent).toBe(
      "無法載入資料集版本 (BACKEND_UNREACHABLE)",
    );
    expect(onRetryDatasets).toHaveBeenCalledOnce();
  });

  test("lists no algorithm before the kind of model is chosen", () => {
    renderForm();

    expect(screen.getByText("先選模型的種類，這裡才會列出可以用的演算法。")).toBeTruthy();
    expect(screen.queryByRole("radio", { name: "Random Forest" })).toBeNull();
  });

  test("lists only the algorithms that support the chosen kind of model", async () => {
    const user = userEvent.setup();
    renderForm();

    await user.click(screen.getByRole("radio", { name: "迴歸 Regression" }));

    const algorithms = within(screen.getByRole("group", { name: "演算法 algorithm" }))
      .getAllByRole("radio")
      .map((radio) => radio.closest("label")?.textContent);
    expect(algorithms).toEqual(["Random Forest", "XGBoost"]);
  });

  test("says so when the backend has no algorithm for the chosen kind of model", async () => {
    const user = userEvent.setup();
    const classificationOnly = TRAINING_OPTIONS.algorithms.filter((algorithm) =>
      algorithm.name === "logistic_regression",
    );
    renderForm({
      options: {
        kind: "ready",
        data: { ...TRAINING_OPTIONS, algorithms: classificationOnly },
        refreshError: null,
      },
    });

    await user.click(screen.getByRole("radio", { name: "迴歸 Regression" }));

    expect(screen.getByText("後端沒有任何支援這種模型的演算法。")).toBeTruthy();
    expect(screen.queryByRole("radio", { name: "Logistic Regression" })).toBeNull();
  });

  test("says an algorithm has no hyperparameters instead of showing an empty section", async () => {
    const user = userEvent.setup();
    const withoutParams = TRAINING_OPTIONS.algorithms.map((algorithm) => ({
      ...algorithm,
      params: [],
    }));
    renderForm({
      options: {
        kind: "ready",
        data: { ...TRAINING_OPTIONS, algorithms: withoutParams },
        refreshError: null,
      },
    });

    await fillMinimal(user);

    expect(screen.getByText("這個演算法沒有可以調整的超參數。")).toBeTruthy();
    expect(screen.queryByText("超參數 Hyperparameters（選填）")).toBeNull();
  });

  test("keeps the hyperparameters open once the user has opened them", async () => {
    const user = userEvent.setup();
    renderForm();
    await fillMinimal(user);
    const section = screen.getByText("超參數 Hyperparameters（選填）").closest("details");
    expect(section?.open).toBe(false);

    await user.click(screen.getByText("超參數 Hyperparameters（選填）"));
    fireEvent(section!, new Event("toggle"));

    expect(section?.open).toBe(true);
  });

  test("does not let an algorithm that is not installed be chosen, and says why", async () => {
    const user = userEvent.setup();
    renderForm();

    await user.click(screen.getByRole("radio", { name: "分類 Classification" }));

    expect(screen.getByRole<HTMLInputElement>("radio", { name: "XGBoost" }).disabled).toBe(true);
    const reasons = within(screen.getByRole("list", { name: "不能使用的演算法" })).getAllByRole(
      "listitem",
    );
    expect(reasons.map((reason) => reason.textContent)).toEqual([
      "XGBoost 不能使用：這個環境沒有安裝 xgboost",
    ]);
  });

  test("shows the hyperparameters of the chosen algorithm with their defaults and ranges", async () => {
    const user = userEvent.setup();
    renderForm();
    await fillMinimal(user);

    const input = screen.getByLabelText<HTMLInputElement>("n_estimators");
    const hint = document.getElementById(input.getAttribute("aria-describedby") ?? "");

    expect(input.value).toBe("");
    expect(hint?.textContent).toBe("留白使用後端的預設值 300（可填 10 到 2,000 的整數）。");
    expect(screen.queryByLabelText("alpha")).toBeNull();
  });

  test("offers calibration and class weight only for a classification model", async () => {
    const user = userEvent.setup();
    renderForm();

    await user.click(screen.getByRole("radio", { name: "分類 Classification" }));
    const calibration = within(screen.getByLabelText("校準方法 calibration")).getAllByRole("option");
    expect(calibration.map((option) => option.textContent)).toEqual([
      "使用後端的預設值（Sigmoid（Platt Scaling））",
      "不校準 None",
      "Sigmoid（Platt Scaling）",
      "Isotonic Regression",
    ]);
    expect(screen.getByLabelText("類別權重 class_weight")).toBeTruthy();

    await user.click(screen.getByRole("radio", { name: "迴歸 Regression" }));

    expect(screen.queryByLabelText("校準方法 calibration")).toBeNull();
    expect(screen.queryByLabelText("類別權重 class_weight")).toBeNull();
  });

  test("shows no field errors before the first submit", () => {
    renderForm();

    expect(screen.queryByRole("alert")).toBeNull();
  });

  test("drops the chosen dataset version when it disappears from the list, instead of sending it", async () => {
    const user = userEvent.setup();
    const fetchMock = stubBackend({ [TRAINING_PATHS.jobs]: successResponse(PENDING_JOB, 202) });
    const client = new QueryClient();
    const form = (datasets: ResourceView<readonly DatasetVersion[]>) => (
      <QueryClientProvider client={client}>
        <TrainingForm
          datasetsView={datasets}
          onRetryDatasets={vi.fn()}
          onRetryOptions={vi.fn()}
          optionsView={OPTIONS}
        />
      </QueryClientProvider>
    );
    const other: DatasetVersion = {
      ...BUILT_VERSION,
      id: "0b7c2f4e-93aa-4c1d-8e55-6f1d2a3b4c5d",
      version: BUILT_VERSION.version + 1,
    };
    const view = render(form({ kind: "ready", data: [BUILT_VERSION, other], refreshError: null }));
    await fillMinimal(user);

    // 重新整理之後，選好的那個版本已經不在清單裡
    view.rerender(form({ kind: "ready", data: [other], refreshError: null }));
    await user.click(submitButton());

    expect(screen.getByLabelText<HTMLSelectElement>(DATASET_LABEL).value).toBe("");
    expect(alerts()).toEqual(["請選擇資料集版本。"]);
    expect(sentBodies(fetchMock)).toEqual([]);
  });

  test("points out every missing field and sends nothing when an empty form is submitted", async () => {
    const user = userEvent.setup();
    const fetchMock = stubBackend({ [TRAINING_PATHS.jobs]: successResponse(PENDING_JOB, 202) });
    renderForm();

    await user.click(submitButton());

    expect(alerts()).toEqual([
      "請輸入模型名稱。",
      "請選擇資料集版本。",
      "請選擇模型的種類。",
      "請選擇演算法。",
    ]);
    expect(sentBodies(fetchMock)).toEqual([]);
  });

  test("opens the hyperparameters and refuses to submit a value outside the range", async () => {
    const user = userEvent.setup();
    const fetchMock = stubBackend({ [TRAINING_PATHS.jobs]: successResponse(PENDING_JOB, 202) });
    renderForm();
    await fillMinimal(user);
    type("n_estimators", "5000");
    const details = screen.getByText("超參數 Hyperparameters（選填）").closest("details");
    expect(details?.open).toBe(false);

    await user.click(submitButton());

    expect(alerts()).toEqual(["請輸入 10 到 2,000 之間的整數，或留白使用預設值。"]);
    expect(details?.open).toBe(true);
    expect(sentBodies(fetchMock)).toEqual([]);
  });

  test("sends only what was filled in and says which job the backend created", async () => {
    const user = userEvent.setup();
    const fetchMock = stubBackend({ [TRAINING_PATHS.jobs]: successResponse(PENDING_JOB, 202) });
    renderForm();
    await fillMinimal(user);

    await user.click(submitButton());

    expect((await screen.findByRole("status")).textContent).toBe(
      "已建立訓練工作 expected-r-rf（等待中 · 11111111），進度會顯示在訓練工作清單。",
    );
    expect(sentBodies(fetchMock)).toEqual([
      {
        name: "setup-outcome-rf",
        dataset_version_id: BUILT_VERSION.id,
        spec: { task: "classification", algorithm: "random_forest", use_sample_weight: true },
      },
    ]);
  });

  test("sends the hyperparameters, calibration, class weight, sample weight and seed that were set", async () => {
    const user = userEvent.setup();
    const fetchMock = stubBackend({ [TRAINING_PATHS.jobs]: successResponse(PENDING_JOB, 202) });
    renderForm();
    await fillMinimal(user);
    type("n_estimators", "500");
    await user.selectOptions(screen.getByLabelText("校準方法 calibration"), "isotonic");
    await user.selectOptions(screen.getByLabelText("類別權重 class_weight"), "balanced");
    await user.click(screen.getByRole("checkbox", { name: "使用樣本權重" }));
    type("亂數種子 seed", "7");

    await user.click(submitButton());
    await screen.findByRole("status");

    expect(sentBodies(fetchMock)).toEqual([
      {
        name: "setup-outcome-rf",
        dataset_version_id: BUILT_VERSION.id,
        spec: {
          task: "classification",
          algorithm: "random_forest",
          params: { n_estimators: 500 },
          calibration: "isotonic",
          class_weight: "balanced",
          use_sample_weight: false,
          seed: 7,
        },
      },
    ]);
  });

  test("drops the algorithm and its hyperparameters when the kind of model changes", async () => {
    const user = userEvent.setup();
    renderForm();
    await fillMinimal(user);
    type("n_estimators", "500");

    await user.click(screen.getByRole("radio", { name: "迴歸 Regression" }));

    expect(screen.getByRole<HTMLInputElement>("radio", { name: "Random Forest" }).checked).toBe(
      false,
    );
    expect(screen.queryByLabelText("n_estimators")).toBeNull();
  });

  test("shows the backend error with the field details when the request is rejected", async () => {
    const user = userEvent.setup();
    stubBackend({
      [TRAINING_PATHS.jobs]: errorResponse(422, "VALIDATION_ERROR", "請求的參數不正確", [
        { loc: ["body", "spec", "params", "n_estimators"], msg: "Input should be less than 2000" },
      ]),
    });
    renderForm();
    await fillMinimal(user);

    await user.click(submitButton());

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toBe(
      "建立訓練工作的請求失敗請求的參數不正確spec.params.n_estimators：Input should be less than 2000VALIDATION_ERROR · HTTP 422",
    );
    expect(screen.queryByRole("status")).toBeNull();
  });

  test("shows the reason when the dataset cannot be used for training", async () => {
    const user = userEvent.setup();
    const message = "資料集版本 btc-eth-2026 v2 沒有切分，不能用來訓練";
    stubBackend({ [TRAINING_PATHS.jobs]: errorResponse(422, "DATASET_NOT_USABLE", message) });
    renderForm();
    await fillMinimal(user, "迴歸 Regression");

    await user.click(submitButton());

    expect((await screen.findByRole("alert")).textContent).toContain(message);
  });
});
