// @vitest-environment happy-dom
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test, vi } from "vitest";

import { metaResponse } from "@/test/datasetFixtures";
import { renderWithProviders } from "@/test/renderWithProviders";
import {
  BACKEND_UNREACHABLE_RESPONSE,
  countRequests,
  stubBackend,
  successResponse,
  type StubResponse,
} from "@/test/stubBackend";
import {
  CLASSIFICATION_DETAIL,
  CLASSIFICATION_METRICS,
  metricsPath,
  predictionsPath,
  PREDICTIONS,
  PREDICTIONS_META,
  REGRESSION_DETAIL,
  REGRESSION_PREDICTION,
  TEST_PREDICTION,
  TRAIN_PREDICTION,
} from "@/test/trainingFixtures";
import type { CalibrationRule, ModelDetail } from "@/types/training";

import { ModelPredictionsPanel } from "./ModelPredictionsPanel";

const MODEL_ID = CLASSIFICATION_DETAIL.id;
const TEST_PAGE = predictionsPath(MODEL_ID);
const TRAIN_PAGE = predictionsPath(MODEL_ID, "limit=25&offset=0&split=train");
const SECOND_PAGE = predictionsPath(MODEL_ID, "limit=25&offset=25&split=test");

const ONLINE: Record<string, StubResponse> = {
  [TEST_PAGE]: metaResponse(PREDICTIONS, PREDICTIONS_META),
};

/** 評估報告裡停利類別的校準函式：斜率是正的，校準沒有改變排序。 */
const RISING_RULE: CalibrationRule = {
  kind: "sigmoid",
  slope: 1.4,
  intercept: -0.2,
  thresholds: [],
  values: [],
};

/** 評估報告的回應：只有停利類別的校準函式不同。 */
function metricsWith(tpRule: CalibrationRule): StubResponse {
  return successResponse({
    ...CLASSIFICATION_METRICS,
    calibration: { ...CLASSIFICATION_METRICS.calibration, parameters: { tp: tpRule } },
  });
}

/**
 * 除非測試另外指定，評估報告回報的是「校準沒有改變排序」。
 * `routes` 留在原型上而不是複製一份：測試中途改掉它（模擬後端恢復）時，替身仍然看得到。
 */
function renderPanel(routes: Record<string, StubResponse>, model: ModelDetail = CLASSIFICATION_DETAIL) {
  const report = metricsPath(model.id);
  const table: Record<string, StubResponse> = Object.create(routes);
  if (!(report in routes)) {
    table[report] = metricsWith(RISING_RULE);
  }
  const fetchMock = stubBackend(table);
  renderWithProviders(<ModelPredictionsPanel model={model} />);
  return fetchMock;
}

function table(): HTMLElement {
  return screen.getByRole("group", { name: "預測" });
}

function headers(): (string | null)[] {
  return within(table())
    .getAllByRole("columnheader")
    .map((header) => header.textContent);
}

/** 主列（有「展開 / 收合」按鈕的列）各儲存格的文字。 */
function rows(): (string | null)[][] {
  return within(table())
    .getAllByRole("row")
    .filter((row) => within(row).queryByRole("button", { name: /展開|收合/ }) !== null)
    .map((row) =>
      within(row)
        .getAllByRole("cell")
        .map((cell) => cell.textContent),
    );
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("ModelPredictionsPanel", () => {
  test("asks for the first page of the test split and shows no values while it loads", () => {
    const fetchMock = renderPanel(ONLINE);

    expect(countRequests(fetchMock, TEST_PAGE)).toBe(1);
    expect((screen.getByRole("radio", { name: "測試 Test" }) as HTMLInputElement).checked).toBe(true);
    expect(screen.queryAllByRole("cell").every((cell) => cell.textContent === "")).toBe(true);
  });

  test("names the outputs as take-profit, stop-loss and timeout probabilities, marked as calibrated", async () => {
    renderPanel(ONLINE);
    await screen.findByText("第 1–2 筆，共 2 筆");

    expect(headers()).toEqual([
      "成立時間",
      "標的",
      "定義",
      "方向",
      "停利機率（校準後）",
      "停損機率（校準後）",
      "逾時機率（校準後）",
      "實際結果（事後）",
      "實際淨 R（事後）",
      "明細",
    ]);
    expect(
      screen.getByText(
        "模型輸出的是停利、停損、逾時三種結果的機率。機率是校準後的（Sigmoid（Platt Scaling））。",
      ),
    ).toBeTruthy();
    expect(document.body.textContent).not.toContain("勝率");
  });

  test("shows each prediction next to what actually happened afterwards", async () => {
    renderPanel(ONLINE);
    await screen.findByText("第 1–2 筆，共 2 筆");

    expect(rows()[0]).toEqual([
      "2026-11-03 19:25 UTC",
      "BTC-USDT-SWAP5m",
      "silver_bullet_5m",
      "做多 Long",
      "38.4%",
      "60.7%",
      "0.9%",
      "先到停利 TP first",
      "+0.79 R",
      "展開",
    ]);
    expect(screen.getByText(/是 Setup 成立之後才發生的（事後資訊），只供對照/)).toBeTruthy();
  });

  test("marks the probabilities as uncalibrated when the model was trained without calibration", async () => {
    renderPanel(ONLINE, {
      ...CLASSIFICATION_DETAIL,
      spec: { ...CLASSIFICATION_DETAIL.spec, calibration: "none" },
    });
    await screen.findByText("第 1–2 筆，共 2 筆");

    expect(headers().slice(4, 7)).toEqual(["停利機率（未校準）", "停損機率（未校準）", "逾時機率（未校準）"]);
    expect(screen.getByText(/這個模型沒有做校準：機率是模型直接輸出的，沒有經過校準。/)).toBeTruthy();
  });

  test("shows the predicted values of each target for an Expected R model", async () => {
    renderPanel(
      { [predictionsPath(REGRESSION_DETAIL.id)]: metaResponse([REGRESSION_PREDICTION], { ...PREDICTIONS_META, total: 1 }) },
      REGRESSION_DETAIL,
    );
    await screen.findByText("第 1–1 筆，共 1 筆");

    expect(headers().slice(4, 10)).toEqual([
      "Expected R",
      "預期 MFE",
      "預期 MAE",
      "預期持有 K 線數",
      "實際結果（事後）",
      "實際淨 R（事後）",
    ]);
    expect(rows()[0].slice(4, 10)).toEqual([
      "+0.57 R",
      "+1.28 R",
      "+0.68 R",
      "13.6",
      "先到停損 SL first",
      "-1.10 R",
    ]);
    expect(screen.getByText(/模型輸出的是各目標的預測值/)).toBeTruthy();
  });

  test("shows only the ranking score, in R, when a row of an Expected R model is expanded", async () => {
    const user = userEvent.setup();
    renderPanel(
      {
        [predictionsPath(REGRESSION_DETAIL.id)]: metaResponse(
          [{ ...REGRESSION_PREDICTION, expected_bars_held: null }],
          { ...PREDICTIONS_META, total: 1 },
        ),
      },
      REGRESSION_DETAIL,
    );
    await screen.findByText("第 1–1 筆，共 1 筆");
    expect(rows()[0][7]).toBe("—");

    await user.click(within(table()).getByRole("button", { name: "展開" }));

    const detail = within(
      document.getElementById(`model-prediction-${REGRESSION_PREDICTION.setup_id}`)!,
    );
    expect(detail.getByText("排序分數 setup_score（預期的淨 R）").nextElementSibling?.textContent).toBe("0.5729");
    expect(detail.queryByText(/risk_score|confidence/)).toBeNull();
    expect(detail.getByText(/單位是目標本身的單位/)).toBeTruthy();
  });

  test("leaves the unit out of the note when the explanation does not say which it is", async () => {
    const user = userEvent.setup();
    renderPanel(ONLINE, {
      ...CLASSIFICATION_DETAIL,
      explanation: { ...CLASSIFICATION_DETAIL.explanation, unit: null },
    });
    await screen.findByText("第 1–2 筆，共 2 筆");

    await user.click(within(table()).getAllByRole("button", { name: "展開" })[0]);

    expect(
      screen.getByText(
        "只列出這一筆貢獻絕對值最大的幾個特徵。貢獻解釋的是校準之前的模型輸出：正值表示那個特徵把校準前的分數往上推。這是模型的依據，不是結果的原因。",
      ),
    ).toBeTruthy();
  });

  test("says it cannot tell whether the probabilities are calibrated when the settings do not say", async () => {
    renderPanel(ONLINE, { ...CLASSIFICATION_DETAIL, spec: {} });
    await screen.findByText("第 1–2 筆，共 2 筆");

    expect(headers().slice(4, 7)).toEqual(["停利機率", "停損機率", "逾時機率"]);
    expect(screen.getByText(/模型的設定沒有記錄校準方法，無法確定這些機率是否經過校準。/)).toBeTruthy();
  });

  test("shows a dash for outputs and results the backend did not report", async () => {
    renderPanel({
      [TEST_PAGE]: metaResponse(
        [
          {
            ...TEST_PREDICTION,
            probability_tp: null,
            probability_sl: null,
            probability_timeout: null,
            actual: { outcome: "cancelled", realized_r_net: null },
          },
        ],
        { ...PREDICTIONS_META, total: 1 },
      ),
    });
    await screen.findByText("第 1–1 筆，共 1 筆");

    expect(rows()[0].slice(4, 9)).toEqual(["—", "—", "—", "未成交取消 Cancelled", "—"]);
  });

  test("shows the scores and the contribution of each feature when a test row is expanded", async () => {
    const user = userEvent.setup();
    renderPanel(ONLINE);
    await screen.findByText("第 1–2 筆，共 2 筆");

    await user.click(within(table()).getAllByRole("button", { name: "展開" })[0]);

    const detail = within(document.getElementById(`model-prediction-${TEST_PREDICTION.setup_id}`)!);
    expect(detail.getByText("Setup 編號").nextElementSibling?.textContent).toBe(TEST_PREDICTION.setup_id);
    expect(detail.getByText("切分").nextElementSibling?.textContent).toBe("測試 Test");
    // 與表格同一個單位、同一個校準註記：同一個數字不會一處是 0.3839、一處是 38.4%
    expect(
      detail.getByText("排序分數 setup_score：停利機率（校準後）").nextElementSibling?.textContent,
    ).toBe("38.4%");
    expect(
      detail.getByText("風險分數 risk_score：停損機率（校準後）").nextElementSibling?.textContent,
    ).toBe("60.7%");
    expect(detail.getByText("確定程度 confidence（1 − 正規化的熵）").nextElementSibling?.textContent).toBe("0.3492");
    const contributions = within(detail.getByRole("table", { name: "各特徵的貢獻" }))
      .getAllByRole("row")
      .slice(1)
      .map((row) =>
        within(row)
          .getAllByRole("cell")
          .map((cell) => cell.textContent),
      );
    expect(contributions).toEqual([
      ["equal_levels_ahead", "18", "+0.2232"],
      ["range_atr", "—（缺值）", "-0.1501"],
    ]);
    expect(detail.getByText(/單位是機率.*這是模型的依據，不是結果的原因。/)).toBeTruthy();
  });

  test("warns that a positive contribution lowers the shown probability when the calibration reverses the ranking", async () => {
    const user = userEvent.setup();
    renderPanel({
      ...ONLINE,
      [metricsPath(MODEL_ID)]: successResponse(CLASSIFICATION_METRICS),
    });
    await screen.findByText(/停利類別的校準斜率是負的：校準把模型原本的排序反了過來。/);

    await user.click(within(table()).getAllByRole("button", { name: "展開" })[0]);

    const detail = within(document.getElementById(`model-prediction-${TEST_PREDICTION.setup_id}`)!);
    expect(
      detail.getByText(
        /貢獻解釋的是校準之前的模型輸出：正值表示那個特徵把校準前的分數往上推。這個模型停利類別的校準斜率是負的，所以正的貢獻反而讓上面的停利機率（校準後）變低。/,
      ),
    ).toBeTruthy();
  });

  test("marks only the take-profit probability as uncalibrated when its class could not be fitted", async () => {
    const user = userEvent.setup();
    renderPanel({
      ...ONLINE,
      [metricsPath(MODEL_ID)]: metricsWith({
        kind: "identity",
        slope: null,
        intercept: null,
        thresholds: null,
        values: null,
      }),
    });
    await screen.findByText(/停利這個類別沒有被校準/);

    expect(headers().slice(4, 7)).toEqual([
      "停利機率（未校準）",
      "停損機率（校準後）",
      "逾時機率（校準後）",
    ]);
    await user.click(within(table()).getAllByRole("button", { name: "展開" })[0]);
    const detail = within(document.getElementById(`model-prediction-${TEST_PREDICTION.setup_id}`)!);
    expect(detail.getByText("排序分數 setup_score：停利機率（未校準）")).toBeTruthy();
    expect(detail.getByText(/正值表示那個特徵把這一筆的分數往上推。/)).toBeTruthy();
    expect(detail.queryByText(/校準之前的模型輸出/)).toBeNull();
  });

  test("falls back to the calibration method alone when the evaluation report cannot be fetched", async () => {
    renderPanel({ ...ONLINE, [metricsPath(MODEL_ID)]: BACKEND_UNREACHABLE_RESPONSE });
    await screen.findByText("第 1–2 筆，共 2 筆");

    expect(headers()[4]).toBe("停利機率（校準後）");
    expect(
      screen.getByText(
        "模型輸出的是停利、停損、逾時三種結果的機率。機率是校準後的（Sigmoid（Platt Scaling））。",
      ),
    ).toBeTruthy();
  });

  test("only points the toggle at the detail while the detail exists", async () => {
    const user = userEvent.setup();
    renderPanel(ONLINE);
    await screen.findByText("第 1–2 筆，共 2 筆");
    const toggle = within(table()).getAllByRole("button", { name: "展開" })[0];

    expect(toggle.getAttribute("aria-controls")).toBeNull();
    await user.click(toggle);

    const collapse = within(table()).getByRole("button", { name: "收合" });
    expect(document.getElementById(collapse.getAttribute("aria-controls")!)).not.toBeNull();
  });

  test("hides the detail again when the row is collapsed", async () => {
    const user = userEvent.setup();
    renderPanel(ONLINE);
    await screen.findByText("第 1–2 筆，共 2 筆");
    await user.click(within(table()).getAllByRole("button", { name: "展開" })[0]);

    await user.click(within(table()).getByRole("button", { name: "收合" }));

    expect(document.getElementById(`model-prediction-${TEST_PREDICTION.setup_id}`)).toBeNull();
  });

  test("says a test row was not explained instead of showing contributions it does not have", async () => {
    const user = userEvent.setup();
    renderPanel(ONLINE);
    await screen.findByText("第 1–2 筆，共 2 筆");

    await user.click(within(table()).getAllByRole("button", { name: "展開" })[1]);

    expect(screen.getByText("這筆測試集的樣本沒有各特徵的貢獻：後端沒有解釋到這一筆。")).toBeTruthy();
    expect(screen.queryByRole("table", { name: "各特徵的貢獻" })).toBeNull();
  });

  test("says the backend reported no contributions when the list is empty", async () => {
    const user = userEvent.setup();
    renderPanel({
      [TEST_PAGE]: metaResponse([{ ...TEST_PREDICTION, contributions: [] }], { ...PREDICTIONS_META, total: 1 }),
    });
    await screen.findByText("第 1–1 筆，共 1 筆");

    await user.click(within(table()).getByRole("button", { name: "展開" }));

    expect(screen.getByText("後端沒有回報這一筆的任何貢獻。")).toBeTruthy();
  });

  test("reads the training split from the backend when it is picked, and says its rows have no contributions", async () => {
    const user = userEvent.setup();
    const fetchMock = renderPanel({
      ...ONLINE,
      [TRAIN_PAGE]: metaResponse([TRAIN_PREDICTION], { ...PREDICTIONS_META, total: 1 }),
    });
    await screen.findByText("第 1–2 筆，共 2 筆");

    await user.click(screen.getByRole("radio", { name: "訓練 Train" }));

    expect(await screen.findByText("第 1–1 筆，共 1 筆")).toBeTruthy();
    expect(countRequests(fetchMock, TRAIN_PAGE)).toBe(1);
    expect(rows()[0].slice(3, 9)).toEqual([
      "做空 Short",
      "41.6%",
      "57.2%",
      "1.3%",
      "先到停損 SL first",
      "-1.94 R",
    ]);
    await user.click(within(table()).getByRole("button", { name: "展開" }));
    expect(screen.getByText("只有測試集的樣本才有各特徵的貢獻；這一筆屬於訓練 Train。")).toBeTruthy();
    expect(
      screen.getByText(/只有測試集是模型與校準器都沒看過的資料；訓練集與驗證集的預測只用來對照/),
    ).toBeTruthy();
  });

  test("asks the backend for the next page and goes back to the first page when the split changes", async () => {
    const user = userEvent.setup();
    const fetchMock = renderPanel({
      [TEST_PAGE]: metaResponse(PREDICTIONS, { total: 27, limit: 25, offset: 0 }),
      [SECOND_PAGE]: metaResponse([TEST_PREDICTION], { total: 27, limit: 25, offset: 25 }),
      [TRAIN_PAGE]: metaResponse([TRAIN_PREDICTION], { ...PREDICTIONS_META, total: 1 }),
    });
    await screen.findByText("第 1–2 筆，共 27 筆");

    await user.click(screen.getByRole("button", { name: "下一頁" }));

    expect(await screen.findByText("第 26–26 筆，共 27 筆")).toBeTruthy();
    expect(countRequests(fetchMock, SECOND_PAGE)).toBe(1);
    await user.click(screen.getByRole("radio", { name: "訓練 Train" }));
    expect(await screen.findByText("第 1–1 筆，共 1 筆")).toBeTruthy();
    expect(countRequests(fetchMock, TRAIN_PAGE)).toBe(1);
  });

  test("says the model has no predictions in the split when the backend returns none", async () => {
    renderPanel({ [TEST_PAGE]: metaResponse([], { ...PREDICTIONS_META, total: 0 }) });

    expect(await screen.findByText("這個模型在測試 Test沒有任何預測。")).toBeTruthy();
    expect(screen.getByText("共 0 筆")).toBeTruthy();
  });

  test("says the predictions could not be loaded, shows no values, and asks again on retry", async () => {
    const user = userEvent.setup();
    const routes: Record<string, StubResponse> = { [TEST_PAGE]: BACKEND_UNREACHABLE_RESPONSE };
    renderPanel(routes);
    expect(await screen.findByText("無法取得這個模型的預測")).toBeTruthy();
    expect(screen.queryByRole("table")).toBeNull();

    Object.assign(routes, ONLINE);
    await user.click(screen.getByRole("button", { name: "重試" }));

    expect(await screen.findByText("第 1–2 筆，共 2 筆")).toBeTruthy();
  });
});
