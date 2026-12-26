// @vitest-environment happy-dom
import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test, vi } from "vitest";

import { TRAINING_ACTIVE_POLL_INTERVAL_MS } from "@/hooks/useTraining";
import { BUILT_VERSION, DATASET_PATHS, DATASET_VERSIONS, metaResponse } from "@/test/datasetFixtures";
import { renderWithProviders } from "@/test/renderWithProviders";
import {
  BACKEND_UNREACHABLE_RESPONSE,
  countRequests,
  stubBackend,
  successResponse,
  type StubResponse,
} from "@/test/stubBackend";
import {
  ACTIVATED_DETAIL,
  ACTIVE_DETAIL,
  ACTIVE_MODEL,
  activatePath,
  CLASSIFICATION_DETAIL,
  CLASSIFICATION_METRICS,
  CLASSIFICATION_MODEL_ID,
  metricsPath,
  modelPath,
  MODELS,
  modelsPath,
  PENDING_JOB,
  predictionsPath,
  PREDICTIONS,
  PREDICTIONS_META,
  REGRESSION_DETAIL,
  REGRESSION_METRICS,
  REGRESSION_MODEL_ID,
  REGRESSION_PREDICTION,
  RUNNING_JOB,
  SUCCEEDED_JOB,
  TRAINING_JOBS,
  TRAINING_OPTIONS,
  TRAINING_PATHS,
} from "@/test/trainingFixtures";
import type { TrainingJob } from "@/types/training";

import { TrainingDashboard } from "./TrainingDashboard";

const READ_PATHS = [
  TRAINING_PATHS.jobs,
  TRAINING_PATHS.options,
  DATASET_PATHS.list,
  TRAINING_PATHS.models,
  TRAINING_PATHS.activeModels,
] as const;

const CLASSIFICATION_ONLY = modelsPath("task=classification");

const ONLINE: Record<string, StubResponse> = {
  [TRAINING_PATHS.jobs]: successResponse(TRAINING_JOBS),
  [TRAINING_PATHS.options]: successResponse(TRAINING_OPTIONS),
  [DATASET_PATHS.list]: successResponse(DATASET_VERSIONS),
  [TRAINING_PATHS.models]: successResponse(MODELS),
  [TRAINING_PATHS.activeModels]: successResponse([]),
};

/** 分類模型的明細、評估報告與第一頁預測。 */
const CLASSIFICATION_ROUTES: Record<string, StubResponse> = {
  [modelPath(CLASSIFICATION_MODEL_ID)]: successResponse(CLASSIFICATION_DETAIL),
  [metricsPath(CLASSIFICATION_MODEL_ID)]: successResponse(CLASSIFICATION_METRICS),
  [predictionsPath(CLASSIFICATION_MODEL_ID)]: metaResponse(PREDICTIONS, PREDICTIONS_META),
};

const REGRESSION_ROUTES: Record<string, StubResponse> = {
  [modelPath(REGRESSION_MODEL_ID)]: successResponse(REGRESSION_DETAIL),
  [metricsPath(REGRESSION_MODEL_ID)]: successResponse(REGRESSION_METRICS),
  [predictionsPath(REGRESSION_MODEL_ID)]: metaResponse([REGRESSION_PREDICTION], PREDICTIONS_META),
};

/** 建立訓練工作成功時後端的回應。 */
const CREATED = successResponse(PENDING_JOB, 202);

const SUMMARY = "最近 2 個訓練工作。";
const CHOOSE_HINT = /在模型版本按「檢視」，或在訓練工作按「檢視模型」/;
const CLASSIFICATION_TITLE = "模型明細 setup-outcome-rf v1";
const REGRESSION_TITLE = "模型明細 expected-r-rf v1";

/** 訓練中的工作完成之後的樣子：同一個 id，登錄了 Expected R 模型。 */
const NEWLY_TRAINED: TrainingJob = {
  ...RUNNING_JOB,
  status: "succeeded",
  stage: null,
  model_id: REGRESSION_MODEL_ID,
  finished_at: "2026-12-26T01:10:09Z",
};

function region(name: string | RegExp): HTMLElement {
  return screen.getByRole("region", { name });
}

function jobsPanel() {
  return within(region("訓練工作 Training Jobs"));
}

function modelsPanel() {
  return within(region("模型版本 Models"));
}

function formPanel() {
  return within(region("建立訓練工作 New Training"));
}

async function renderOnline(routes: Record<string, StubResponse> = { ...ONLINE }) {
  const fetchMock = stubBackend(routes);
  renderWithProviders(<TrainingDashboard />);
  await screen.findByText(SUMMARY);
  await modelsPanel().findAllByRole("button", { name: "檢視" });
  return fetchMock;
}

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("TrainingDashboard", () => {
  test("says it is reading before the backend answers and shows no values", () => {
    stubBackend(ONLINE);

    renderWithProviders(<TrainingDashboard />);

    expect(screen.getByRole("heading", { level: 1, name: "模型訓練 Model Training" })).toBeTruthy();
    expect(screen.getByText("正在讀取訓練工作…")).toBeTruthy();
    expect(screen.queryAllByRole("cell")).toHaveLength(0);
  });

  test("shows the jobs, the form, the models, which model is in use and a hint to pick a model", async () => {
    await renderOnline({ ...ONLINE, [TRAINING_PATHS.activeModels]: successResponse([ACTIVE_MODEL]) });

    expect(jobsPanel().getByText("訓練集有成交的樣本只有 31 筆（至少要 50 筆）")).toBeTruthy();
    const form = within(region("建立訓練工作 New Training"));
    expect(await form.findByRole("radio", { name: "分類 Classification" })).toBeTruthy();
    expect(await form.findByRole("option", { name: /btc-eth-2026 v2/ })).toBeTruthy();
    expect(modelsPanel().getAllByText("沒有比基準好").length).toBe(2);
    expect(
      (await modelsPanel().findByRole("list", { name: "使用中的模型" })).textContent,
    ).toContain("setup-outcome-lr v3");
    expect(within(region("模型明細 Model")).getByText(CHOOSE_HINT)).toBeTruthy();
  });

  test("requests only the same-origin proxy paths, and nothing that writes", async () => {
    const fetchMock = await renderOnline();
    await within(region("建立訓練工作 New Training")).findByRole("option", { name: /btc-eth-2026 v2/ });

    expect(new Set(fetchMock.mock.calls.map(([path]) => path))).toEqual(new Set(READ_PATHS));
    expect(fetchMock.mock.calls.every(([, init]) => init?.method === "GET")).toBe(true);
  });

  test("shows an error in every panel, and no values, when the backend is offline", async () => {
    stubBackend(Object.fromEntries(READ_PATHS.map((path) => [path, BACKEND_UNREACHABLE_RESPONSE])));

    renderWithProviders(<TrainingDashboard />);

    expect(await screen.findByText("目前無法取得訓練工作。")).toBeTruthy();
    expect(await screen.findByText("無法取得訓練工作")).toBeTruthy();
    expect(await screen.findByText("無法取得訓練的選項")).toBeTruthy();
    expect(await screen.findByText("無法取得模型清單")).toBeTruthy();
    expect(await screen.findByText(/無法取得使用中的模型/)).toBeTruthy();
    expect(screen.queryByRole("table")).toBeNull();
    expect(screen.queryByText(/setup-outcome|\d{4}-\d{2}-\d{2}/)).toBeNull();
  });

  test("asks the backend for everything again when refresh is pressed", async () => {
    const user = userEvent.setup();
    const fetchMock = await renderOnline();
    await within(region("建立訓練工作 New Training")).findByRole("option", { name: /btc-eth-2026 v2/ });

    await user.click(screen.getByRole("button", { name: "重新整理" }));

    await waitFor(() => {
      for (const path of READ_PATHS) {
        expect(countRequests(fetchMock, path)).toBe(2);
      }
    });
  });

  test("reads each panel again when its own retry is pressed", async () => {
    const user = userEvent.setup();
    const routes: Record<string, StubResponse> = Object.fromEntries(
      READ_PATHS.map((path) => [path, BACKEND_UNREACHABLE_RESPONSE]),
    );
    stubBackend(routes);
    renderWithProviders(<TrainingDashboard />);
    await jobsPanel().findByText("無法取得訓練工作");
    const form = within(region("建立訓練工作 New Training"));
    await form.findByText("無法取得訓練的選項");
    await modelsPanel().findByText("無法取得模型清單");
    await modelsPanel().findByText(/無法取得使用中的模型/);

    Object.assign(routes, ONLINE, {
      [DATASET_PATHS.list]: BACKEND_UNREACHABLE_RESPONSE,
    });
    await user.click(jobsPanel().getByRole("button", { name: "重試" }));
    await user.click(form.getByRole("button", { name: "重試" }));
    for (const retry of modelsPanel().getAllByRole("button", { name: "重試" })) {
      await user.click(retry);
    }

    expect(await jobsPanel().findByText("訓練集有成交的樣本只有 31 筆（至少要 50 筆）")).toBeTruthy();
    expect(await modelsPanel().findAllByRole("button", { name: "檢視" })).toHaveLength(2);
    expect(await modelsPanel().findByRole("list", { name: "使用中的模型" })).toBeTruthy();
    // 選項回來之後表單整個換掉，要重新找一次。
    expect(await formPanel().findByText(/無法載入資料集版本/)).toBeTruthy();

    routes[DATASET_PATHS.list] = successResponse(DATASET_VERSIONS);
    await user.click(formPanel().getByRole("button", { name: "重試" }));

    expect(await formPanel().findByRole("option", { name: /btc-eth-2026 v2/ })).toBeTruthy();
  });

  test("asks the backend for only one kind of model when the list is filtered", async () => {
    const user = userEvent.setup();
    const fetchMock = await renderOnline({
      ...ONLINE,
      [CLASSIFICATION_ONLY]: successResponse([MODELS[1]]),
    });

    await user.selectOptions(modelsPanel().getByLabelText("模型的種類"), "classification");

    await waitFor(() => expect(modelsPanel().getAllByRole("button", { name: "檢視" })).toHaveLength(1));
    expect(countRequests(fetchMock, CLASSIFICATION_ONLY)).toBe(1);
    expect(modelsPanel().queryByText("expected-r-rf")).toBeNull();
  });

  test("puts a newly requested job at the top of the list and starts updating by itself", async () => {
    const user = userEvent.setup();
    const routes: Record<string, StubResponse> = { ...ONLINE };
    const fetchMock = await renderOnline(routes);
    const form = within(region("建立訓練工作 New Training"));
    await form.findByRole("option", { name: /btc-eth-2026 v2/ });
    fireEvent.change(form.getByLabelText("模型名稱"), { target: { value: "expected-r-rf" } });
    await user.selectOptions(form.getByLabelText("資料集版本"), BUILT_VERSION.id);
    await user.click(form.getByRole("radio", { name: "迴歸 Regression" }));
    await user.click(form.getByRole("radio", { name: "Random Forest" }));

    // 送出的 POST 回傳新建立的工作；之後重新取得的清單裡有它。
    fetchMock.mockImplementationOnce(async () => Response.json(CREATED.body, { status: CREATED.status }));
    routes[TRAINING_PATHS.jobs] = successResponse([PENDING_JOB, ...TRAINING_JOBS]);
    await user.click(form.getByRole("button", { name: "開始訓練" }));

    expect((await form.findByRole("status")).textContent).toContain("已建立訓練工作 expected-r-rf");
    expect(await jobsPanel().findByText("自動更新中")).toBeTruthy();
    expect(within(jobsPanel().getAllByRole("row")[1]).getByText("等待中")).toBeTruthy();
    expect(screen.getByText("最近 3 個訓練工作，其中 1 個進行中。")).toBeTruthy();
  });

  test("polls while a job is training, then reads the models again once it has finished", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const routes: Record<string, StubResponse> = {
      ...ONLINE,
      [TRAINING_PATHS.jobs]: successResponse([RUNNING_JOB]),
      [TRAINING_PATHS.models]: successResponse([MODELS[1]]),
    };
    const fetchMock = stubBackend(routes);
    renderWithProviders(<TrainingDashboard />);
    expect(await jobsPanel().findByText("自動更新中")).toBeTruthy();
    expect(jobsPanel().getByText("階段：訓練模型 Training")).toBeTruthy();
    await waitFor(() => expect(modelsPanel().getAllByRole("button", { name: "檢視" })).toHaveLength(1));
    const modelRequests = countRequests(fetchMock, TRAINING_PATHS.models);
    const activeRequests = countRequests(fetchMock, TRAINING_PATHS.activeModels);

    routes[TRAINING_PATHS.jobs] = successResponse([NEWLY_TRAINED]);
    routes[TRAINING_PATHS.models] = successResponse(MODELS);
    await act(() => vi.advanceTimersByTimeAsync(TRAINING_ACTIVE_POLL_INTERVAL_MS));

    expect(await jobsPanel().findByRole("button", { name: "檢視模型" })).toBeTruthy();
    expect(jobsPanel().queryByText("自動更新中")).toBeNull();
    await waitFor(() => expect(modelsPanel().getAllByRole("button", { name: "檢視" })).toHaveLength(2));
    expect(countRequests(fetchMock, TRAINING_PATHS.models)).toBe(modelRequests + 1);
    expect(countRequests(fetchMock, TRAINING_PATHS.activeModels)).toBe(activeRequests + 1);

    const pollsWhenSettled = countRequests(fetchMock, TRAINING_PATHS.jobs);
    await act(() => vi.advanceTimersByTimeAsync(TRAINING_ACTIVE_POLL_INTERVAL_MS * 3));

    expect(countRequests(fetchMock, TRAINING_PATHS.jobs)).toBe(pollsWhenSettled);
  });
});

describe("TrainingDashboard model detail", () => {
  test("shows the model the user picks from the list and marks it as being viewed", async () => {
    const user = userEvent.setup();
    await renderOnline({ ...ONLINE, ...CLASSIFICATION_ROUTES });

    await user.click(modelsPanel().getAllByRole("button", { name: "檢視" })[1]);

    const detail = within(await screen.findByRole("region", { name: CLASSIFICATION_TITLE }));
    expect(detail.getByText("沒有比基準好")).toBeTruthy();
    expect(await within(region("預測 Predictions")).findByText("第 1–2 筆，共 2 筆")).toBeTruthy();
    expect(screen.queryByText(CHOOSE_HINT)).toBeNull();
    expect(modelsPanel().getByRole("button", { name: "檢視中" }).getAttribute("aria-pressed")).toBe("true");
    expect(jobsPanel().getByRole("button", { name: "檢視中" }).getAttribute("aria-pressed")).toBe("true");
  });

  test("brings the detail into view and moves the focus to it when a model is picked", async () => {
    const user = userEvent.setup();
    await renderOnline({ ...ONLINE, ...CLASSIFICATION_ROUTES });
    const detail = screen.getByTestId("selected-model");
    const scrollIntoView = vi.spyOn(detail, "scrollIntoView");
    // 還沒有選模型時不搶焦點、也不捲動：頁面一打開就跳到最下方會很奇怪
    expect(document.activeElement).not.toBe(detail);

    await user.click(modelsPanel().getAllByRole("button", { name: "檢視" })[1]);

    await waitFor(() => expect(scrollIntoView).toHaveBeenCalledOnce());
    expect(document.activeElement).toBe(detail);
  });

  test("jumps from a finished job to the model it trained", async () => {
    const user = userEvent.setup();
    const fetchMock = await renderOnline({ ...ONLINE, ...CLASSIFICATION_ROUTES });

    await user.click(jobsPanel().getByRole("button", { name: "檢視模型" }));

    expect(await screen.findByRole("region", { name: CLASSIFICATION_TITLE })).toBeTruthy();
    expect(countRequests(fetchMock, modelPath(SUCCEEDED_JOB.model_id ?? ""))).toBe(1);
  });

  test("opens the model in use from the summary above the list", async () => {
    const user = userEvent.setup();
    await renderOnline({
      ...ONLINE,
      [TRAINING_PATHS.activeModels]: successResponse([ACTIVE_MODEL]),
      [modelPath(ACTIVE_MODEL.id)]: successResponse(ACTIVE_DETAIL),
      [metricsPath(ACTIVE_MODEL.id)]: successResponse({ ...CLASSIFICATION_METRICS, model_id: ACTIVE_MODEL.id }),
      [predictionsPath(ACTIVE_MODEL.id)]: metaResponse(PREDICTIONS, PREDICTIONS_META),
    });
    const active = within(await modelsPanel().findByRole("list", { name: "使用中的模型" }));

    await user.click(active.getByRole("button", { name: "檢視" }));

    const detail = within(await screen.findByRole("region", { name: "模型明細 setup-outcome-lr v3" }));
    expect(detail.getByText("比基準好")).toBeTruthy();
    expect(detail.getByText("使用中")).toBeTruthy();
  });

  test("starts the detail over when another model is picked", async () => {
    const user = userEvent.setup();
    await renderOnline({
      ...ONLINE,
      ...CLASSIFICATION_ROUTES,
      ...REGRESSION_ROUTES,
      [predictionsPath(CLASSIFICATION_MODEL_ID, "limit=25&offset=0&split=train")]: metaResponse([], {
        ...PREDICTIONS_META,
        total: 0,
      }),
    });
    await user.click(modelsPanel().getAllByRole("button", { name: "檢視" })[1]);
    await screen.findByRole("region", { name: CLASSIFICATION_TITLE });
    await user.click(await within(region("預測 Predictions")).findByRole("radio", { name: "訓練 Train" }));

    await user.click(modelsPanel().getByRole("button", { name: "檢視" }));

    expect(await screen.findByRole("region", { name: REGRESSION_TITLE })).toBeTruthy();
    expect(screen.queryByRole("region", { name: CLASSIFICATION_TITLE })).toBeNull();
    const predictions = within(region("預測 Predictions"));
    expect(await predictions.findByText("第 1–1 筆，共 2 筆")).toBeTruthy();
    expect((predictions.getByRole("radio", { name: "測試 Test" }) as HTMLInputElement).checked).toBe(true);
  });

  test("reads the model lists again after a model is activated, and marks which one is in use", async () => {
    const user = userEvent.setup();
    const routes: Record<string, StubResponse> = {
      ...ONLINE,
      ...CLASSIFICATION_ROUTES,
      [activatePath(CLASSIFICATION_MODEL_ID)]: successResponse(ACTIVATED_DETAIL),
    };
    const fetchMock = await renderOnline(routes);
    await user.click(modelsPanel().getAllByRole("button", { name: "檢視" })[1]);
    const detail = within(await screen.findByRole("region", { name: CLASSIFICATION_TITLE }));
    const listRequests = countRequests(fetchMock, TRAINING_PATHS.models);

    await user.click(detail.getByRole("button", { name: "啟用這個模型" }));
    routes[modelPath(CLASSIFICATION_MODEL_ID)] = successResponse(ACTIVATED_DETAIL);
    routes[TRAINING_PATHS.activeModels] = successResponse([{ ...MODELS[1], ...pickActivation() }]);
    await user.click(detail.getByRole("button", { name: "確定啟用" }));

    expect(await detail.findByText("使用中")).toBeTruthy();
    await waitFor(() =>
      expect(modelsPanel().getByRole("list", { name: "使用中的模型" }).textContent).toContain(
        "setup-outcome-rf v1",
      ),
    );
    expect(countRequests(fetchMock, TRAINING_PATHS.models)).toBe(listRequests + 1);
  });
});

/** 啟用之後清單裡那個模型多出來的欄位。 */
function pickActivation() {
  const { is_active, activated_at, activated_by } = ACTIVATED_DETAIL;
  return { is_active, activated_at, activated_by };
}
