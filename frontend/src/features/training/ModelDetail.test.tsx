// @vitest-environment happy-dom
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test, vi } from "vitest";

import { errorResponse } from "@/test/analysisFixtures";
import { metaResponse } from "@/test/datasetFixtures";
import { renderWithProviders } from "@/test/renderWithProviders";
import { countRequests, stubBackend, successResponse, type StubResponse } from "@/test/stubBackend";
import {
  ACTIVATED_DETAIL,
  activatePath,
  challengesPath,
  CLASSIFICATION_DETAIL,
  CLASSIFICATION_METRICS,
  CLASSIFICATION_MODEL_ID,
  deactivatePath,
  GATES_FAILED_RESPONSE,
  metricsPath,
  modelPath,
  predictionsPath,
  PREDICTIONS,
  PREDICTIONS_META,
  TEST_REUSE_NOTE,
  TEST_SAMPLE_WARNING,
} from "@/test/trainingFixtures";

import { ModelDetail } from "./ModelDetail";

const MODEL = modelPath(CLASSIFICATION_MODEL_ID);
const METRICS = metricsPath(CLASSIFICATION_MODEL_ID);
const PREDICTIONS_PAGE = predictionsPath(CLASSIFICATION_MODEL_ID);
const ACTIVATE = activatePath(CLASSIFICATION_MODEL_ID);
const DEACTIVATE = deactivatePath(CLASSIFICATION_MODEL_ID);
const DETAIL_TITLE = "模型明細 setup-outcome-rf v1";

function onlineRoutes(): Record<string, StubResponse> {
  return {
    [MODEL]: successResponse(CLASSIFICATION_DETAIL),
    [METRICS]: successResponse(CLASSIFICATION_METRICS),
    [PREDICTIONS_PAGE]: metaResponse(PREDICTIONS, PREDICTIONS_META),
    [challengesPath(CLASSIFICATION_MODEL_ID)]: successResponse([]),
  };
}

function renderDetail(routes: Record<string, StubResponse> = onlineRoutes()) {
  const fetchMock = stubBackend(routes);
  renderWithProviders(<ModelDetail modelId={CLASSIFICATION_MODEL_ID} />);
  return fetchMock;
}

async function findOverview() {
  return within(await screen.findByRole("region", { name: DETAIL_TITLE }));
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("ModelDetail", () => {
  test("says the model is loading and shows nothing that depends on it yet", () => {
    renderDetail();

    expect(within(screen.getByRole("region", { name: "模型明細 Model" })).getByRole("status").textContent).toBe(
      "正在讀取模型明細…",
    );
    expect(screen.queryByRole("region", { name: "模型解釋 SHAP" })).toBeNull();
    expect(screen.queryByRole("region", { name: "預測 Predictions" })).toBeNull();
    expect(screen.queryByRole("region", { name: "來源與可追溯性 Provenance" })).toBeNull();
  });

  test("shows the verdict with its warning, the activation checks, the report, the explanation, the predictions and the provenance", async () => {
    renderDetail();

    const overview = await findOverview();
    expect(overview.getByText("沒有比基準好")).toBeTruthy();
    expect(overview.getByText(TEST_SAMPLE_WARNING)).toBeTruthy();
    expect(overview.getByRole("list", { name: "啟用檢查" })).toBeTruthy();
    expect(await within(screen.getByRole("region", { name: "評估報告 Evaluation" })).findByText("樣本數 Samples")).toBeTruthy();
    expect(within(screen.getByRole("region", { name: "模型解釋 SHAP" })).getByText("整體 Overall")).toBeTruthy();
    expect(await within(screen.getByRole("region", { name: "預測 Predictions" })).findByText("第 1–2 筆，共 2 筆")).toBeTruthy();
    expect(within(screen.getByRole("region", { name: "來源與可追溯性 Provenance" })).getByText(TEST_REUSE_NOTE)).toBeTruthy();
  });

  test("reads the model and its report side by side, and the predictions once the model is known", async () => {
    const fetchMock = renderDetail();

    expect(countRequests(fetchMock, MODEL)).toBe(1);
    expect(countRequests(fetchMock, METRICS)).toBe(1);
    expect(countRequests(fetchMock, PREDICTIONS_PAGE)).toBe(0);
    await findOverview();
    await waitFor(() => expect(countRequests(fetchMock, PREDICTIONS_PAGE)).toBe(1));
    expect(fetchMock.mock.calls.every(([, init]) => init?.method === "GET")).toBe(true);
  });

  test("says the model could not be loaded and reads it again on retry, while the report still shows", async () => {
    const user = userEvent.setup();
    const routes = { ...onlineRoutes(), [MODEL]: errorResponse(404, "MODEL_NOT_FOUND", "找不到這個模型") };
    renderDetail(routes);
    const card = within(screen.getByRole("region", { name: "模型明細 Model" }));
    expect(await card.findByText("無法取得模型明細")).toBeTruthy();
    expect(card.getByText("MODEL_NOT_FOUND · HTTP 404")).toBeTruthy();
    expect(await within(screen.getByRole("region", { name: "評估報告 Evaluation" })).findByText("樣本數 Samples")).toBeTruthy();
    expect(screen.queryByRole("region", { name: "預測 Predictions" })).toBeNull();

    routes[MODEL] = successResponse(CLASSIFICATION_DETAIL);
    await user.click(card.getByRole("button", { name: "重試" }));

    expect(await screen.findByRole("region", { name: DETAIL_TITLE })).toBeTruthy();
  });

  test("marks the model in use after it is activated, reads it again and offers to deactivate it", async () => {
    const user = userEvent.setup();
    const routes = { ...onlineRoutes(), [ACTIVATE]: successResponse(ACTIVATED_DETAIL) };
    const fetchMock = renderDetail(routes);
    const overview = await findOverview();
    expect(overview.getByText("未使用")).toBeTruthy();

    await user.click(overview.getByRole("button", { name: "啟用這個模型" }));
    routes[MODEL] = successResponse(ACTIVATED_DETAIL);
    await user.click(overview.getByRole("button", { name: "確定啟用" }));

    expect(await overview.findByText("使用中")).toBeTruthy();
    expect(overview.getByText("啟用於 2026-12-26 03:00:00 UTC · admin")).toBeTruthy();
    expect(overview.getByRole("status").textContent).toContain("已啟用 setup-outcome-rf v1");
    expect(overview.getByRole("button", { name: "停用這個模型" })).toBeTruthy();
    await waitFor(() => expect(countRequests(fetchMock, MODEL)).toBe(2));
  });

  test("leaves the model unused and lists the failed checks when the backend refuses to activate it", async () => {
    const user = userEvent.setup();
    const fetchMock = renderDetail({ ...onlineRoutes(), [ACTIVATE]: GATES_FAILED_RESPONSE });
    const overview = await findOverview();

    await user.click(overview.getByRole("button", { name: "啟用這個模型" }));
    await user.click(overview.getByRole("button", { name: "確定啟用" }));

    expect(await overview.findByText("啟用沒有成功")).toBeTruthy();
    expect(within(overview.getByRole("list", { name: "沒有通過的檢查" })).getAllByRole("listitem")).toHaveLength(3);
    expect(overview.getByText("未使用")).toBeTruthy();
    expect(overview.queryByText("使用中")).toBeNull();
    await waitFor(() => expect(countRequests(fetchMock, MODEL)).toBe(2));
  });

  test("marks the model unused again after it is deactivated", async () => {
    const user = userEvent.setup();
    const routes = {
      ...onlineRoutes(),
      [MODEL]: successResponse(ACTIVATED_DETAIL),
      [DEACTIVATE]: successResponse(CLASSIFICATION_DETAIL),
    };
    renderDetail(routes);
    const overview = await findOverview();
    expect(overview.getByText("使用中")).toBeTruthy();

    await user.click(overview.getByRole("button", { name: "停用這個模型" }));
    routes[MODEL] = successResponse(CLASSIFICATION_DETAIL);
    await user.click(overview.getByRole("button", { name: "確定停用" }));

    expect(await overview.findByText("未使用")).toBeTruthy();
    expect(overview.getByRole("status").textContent).toContain("已停用 setup-outcome-rf v1");
    expect(overview.getByRole("button", { name: "啟用這個模型" })).toBeTruthy();
  });
});
