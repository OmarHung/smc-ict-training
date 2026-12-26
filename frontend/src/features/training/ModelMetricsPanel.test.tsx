// @vitest-environment happy-dom
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test, vi } from "vitest";

import { errorResponse } from "@/test/analysisFixtures";
import { renderWithProviders } from "@/test/renderWithProviders";
import { stubBackend, successResponse, type StubResponse } from "@/test/stubBackend";
import {
  CLASSIFICATION_METRICS,
  CLASSIFICATION_MODEL_ID,
  metricsPath,
  REGRESSION_METRICS,
} from "@/test/trainingFixtures";
import type { ModelMetrics } from "@/types/training";

import { ModelMetricsPanel } from "./ModelMetricsPanel";

function renderPanel(modelId: string, response: StubResponse) {
  const fetchMock = stubBackend({ [metricsPath(modelId)]: response });
  renderWithProviders(<ModelMetricsPanel modelId={modelId} />);
  return fetchMock;
}

async function renderReport(report: ModelMetrics) {
  renderPanel(report.model_id, successResponse(report));
  await screen.findByRole("heading", { name: "樣本數 Samples" });
}

/** 一張表格的每一列，各儲存格的文字。 */
function tableRows(label: string): (string | null)[][] {
  const table = within(screen.getByRole("group", { name: label })).getByRole("table");
  return within(table)
    .getAllByRole("row")
    .slice(1)
    .map((row) =>
      within(row)
        .getAllByRole("cell")
        .map((cell) => cell.textContent),
    );
}

function headers(label: string): (string | null)[] {
  return within(screen.getByRole("group", { name: label }))
    .getAllByRole("columnheader")
    .map((header) => header.textContent);
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("ModelMetricsPanel", () => {
  test("says the report is loading and shows no numbers", () => {
    renderPanel(CLASSIFICATION_MODEL_ID, successResponse(CLASSIFICATION_METRICS));

    expect(screen.getByRole("status").textContent).toBe("正在讀取評估報告…");
    expect(screen.queryByRole("table")).toBeNull();
  });

  test("says the report could not be loaded and asks again on retry", async () => {
    const user = userEvent.setup();
    const fetchMock = renderPanel(
      CLASSIFICATION_MODEL_ID,
      errorResponse(404, "NOT_FOUND", "找不到這個模型"),
    );

    await user.click(await screen.findByRole("button", { name: "重試" }));

    expect(screen.getByText("無法取得評估報告")).toBeTruthy();
    expect(fetchMock.mock.calls.length).toBe(2);
  });

  describe("a classification model", () => {
    test("shows how many samples each split has, in training order", async () => {
      await renderReport(CLASSIFICATION_METRICS);

      const samples = screen.getByRole("heading", { name: "樣本數 Samples" }).parentElement;
      expect(samples?.querySelector("dl")?.textContent).toBe(
        "訓練 Train705 筆驗證 Validation154 筆測試 Test172 筆",
      );
    });

    test("describes the baseline the model is compared with", async () => {
      await renderReport(CLASSIFICATION_METRICS);

      const baseline = screen.getByRole("heading", { name: "基準 Baseline" }).parentElement;
      expect(baseline?.querySelector("dl")?.textContent).toBe(
        "基準的種類訓練集裡各類別的比例 class_prior配適用的資料訓練 Train" +
          "基準的機率：停利 TP31.1%基準的機率：停損 SL66.1%基準的機率：逾時 Timeout2.8%",
      );
    });

    test("says when the baseline went through the same calibration as the model", async () => {
      await renderReport({
        ...CLASSIFICATION_METRICS,
        baseline: {
          kind: "calibrated_class_prior",
          fitted_on: "train+validation",
          probabilities: { sl: 0.6675, tp: 0.2983, timeout: 0.0342 },
          train_probabilities: { sl: 0.661, tp: 0.3106, timeout: 0.0284 },
          values: null,
        },
      });

      const baseline = screen.getByRole("heading", { name: "基準 Baseline" }).parentElement;
      expect(baseline?.querySelector("dl")?.textContent).toBe(
        "基準的種類同一套流程、沒有特徵：訓練集的比例經過同樣的校準 calibrated_class_prior" +
          "配適用的資料訓練集的比例，再用驗證集校準" +
          "基準的機率：停利 TP29.8%基準的機率：停損 SL66.8%基準的機率：逾時 Timeout3.4%" +
          "訓練集的比例：停利 TP31.1%訓練集的比例：停損 SL66.1%訓練集的比例：逾時 Timeout2.8%",
      );
    });

    test("shows next to the ECE what sampling noise alone would give", async () => {
      const test = CLASSIFICATION_METRICS.splits?.test;
      if (!test?.calibrated) {
        throw new Error("測試資料缺少測試集校準後的指標");
      }
      await renderReport({
        ...CLASSIFICATION_METRICS,
        splits: {
          ...CLASSIFICATION_METRICS.splits,
          test: { ...test, calibrated: { ...test.calibrated, calibration_noise_tp: 0.0872 } },
        },
      });

      expect(headers("測試 Test校準前後的分數")).toContain("ECE 的抽樣雜訊");
      expect(tableRows("測試 Test校準前後的分數")[1]).toEqual([
        "校準後",
        "0.2015",
        "0.4588",
        "0.7201",
        "0.1088",
        "0.0872",
      ]);
    });

    test("puts before calibration, after calibration and the baseline side by side", async () => {
      await renderReport(CLASSIFICATION_METRICS);

      expect(headers("各切分的指標").slice(0, 7)).toEqual([
        "切分",
        "機率",
        "樣本數",
        "Log Loss",
        "Brier（三類）",
        "Brier（停利）",
        "ECE（停利）",
      ]);
      const rows = tableRows("各切分的指標").map((cells) => cells.slice(0, 7));
      expect(rows).toEqual([
        ["訓練 Train", "校準前", "705", "0.2189", "0.1018", "0.0507", "0.1407"],
        ["測試 Test", "校準前", "172", "0.8617", "0.5304", "0.2369", "0.2031"],
        ["測試 Test", "校準後", "172", "0.7201", "0.4588", "0.2015", "0.1088"],
        ["測試 Test", "基準", "172", "0.7529", "0.4593", "0.2022", "0.0847"],
      ]);
    });

    test("shows the ranking numbers and the observed and predicted take-profit shares", async () => {
      await renderReport(CLASSIFICATION_METRICS);

      expect(headers("各切分的指標").slice(7)).toEqual([
        "ROC AUC（停利）",
        "PR AUC（停利）",
        "Accuracy",
        "實際停利的比例",
        "平均預測的停利機率",
      ]);
      expect(tableRows("各切分的指標")[2].slice(7)).toEqual([
        "0.5276",
        "0.3367",
        "68.0%",
        "27.9%",
        "29.2%",
      ]);
    });

    test("says plainly that the model does not beat the baseline when the interval includes zero", async () => {
      await renderReport(CLASSIFICATION_METRICS);

      expect(tableRows("與基準比較")).toEqual([
        [
          "測試 Test",
          "+0.0328（-0.0066 ～ +0.0831）",
          "沒有比基準好",
          "+0.0005（-0.0127 ～ +0.0154）",
          "沒有比基準好",
          "+0.0436",
          "+0.0011",
        ],
      ]);
      expect(screen.getByText(/區間包含 0 就是沒有證據顯示模型比基準好/)).toBeTruthy();
    });

    test("draws the calibration curve of the test set, before and after calibration together", async () => {
      await renderReport(CLASSIFICATION_METRICS);

      const chart = screen.getByRole("img", {
        name: "測試 Test的校準曲線：橫軸是預測的停利機率，縱軸是實際停利的比例",
      });
      const tooltips = [...chart.querySelectorAll("title")].map((title) => title.textContent);
      expect(tooltips).toEqual([
        "校準前：平均預測 6.7%，實際 16.7%，58 筆",
        "校準前：平均預測 12.1%，實際 44.4%，57 筆",
        "校準前：平均預測 71.0%，實際 26.3%，57 筆",
        "校準後（模型最後輸出的機率）：平均預測 22.8%，實際 38.9%，58 筆",
        "校準後（模型最後輸出的機率）：平均預測 25.5%，實際 16.7%，57 筆",
        "校準後（模型最後輸出的機率）：平均預測 38.4%，實際 29.8%，57 筆",
      ]);
      expect(chart.querySelectorAll("polyline")).toHaveLength(2);
    });

    test("labels both axes, the diagonal and the sample count of the bins", async () => {
      await renderReport(CLASSIFICATION_METRICS);

      const chart = screen.getByRole("img", { name: /校準曲線/ });
      const texts = [...chart.querySelectorAll("text")].map((text) => text.textContent);
      expect(texts).toContain("預測的停利機率（每格的平均）");
      expect(texts).toContain("實際停利的比例");
      expect(texts).toContain("n=58");
      expect(texts.filter((text) => text === "100.0%")).toHaveLength(2);
      const legend = within(screen.getByRole("list", { name: "圖例" })).getAllByRole("listitem");
      expect(legend.map((item) => item.textContent)).toEqual([
        "校準前",
        "校準後（模型最後輸出的機率）",
        "完全校準（預測 = 實際）",
      ]);
    });

    test("lists every bin with its sample count under the chart", async () => {
      await renderReport(CLASSIFICATION_METRICS);

      expect(tableRows("測試 Test校準曲線的每一格")).toEqual([
        ["校準前", "1", "58", "6.7%", "16.7%"],
        ["校準前", "2", "57", "12.1%", "44.4%"],
        ["校準前", "3", "57", "71.0%", "26.3%"],
        ["校準後", "1", "58", "22.8%", "38.9%"],
        ["校準後", "2", "57", "25.5%", "16.7%"],
        ["校準後", "3", "57", "38.4%", "29.8%"],
      ]);
    });

    test("shows the Brier score, log loss and ECE before and after calibration", async () => {
      await renderReport(CLASSIFICATION_METRICS);

      expect(headers("測試 Test校準前後的分數")).toEqual([
        "機率",
        "Brier Score（停利）",
        "Brier Score（三類）",
        "Log Loss",
        "ECE（停利）",
        "ECE 的抽樣雜訊",
      ]);
      expect(tableRows("測試 Test校準前後的分數")).toEqual([
        ["校準前", "0.2369", "0.5304", "0.8617", "0.2031", "—"],
        ["校準後", "0.2015", "0.4588", "0.7201", "0.1088", "—"],
      ]);
    });

    test("switches the calibration curve to another split", async () => {
      const user = userEvent.setup();
      await renderReport(CLASSIFICATION_METRICS);

      await user.click(screen.getByRole("radio", { name: "訓練 Train" }));

      const chart = screen.getByRole("img", { name: /^訓練 Train的校準曲線/ });
      expect(chart.querySelectorAll("polyline")).toHaveLength(1);
      expect(tableRows("訓練 Train校準曲線的每一格").map((cells) => cells[0])).toEqual([
        "校準前",
        "校準前",
      ]);
    });

    test("says how the calibrator was fitted and warns when it reverses the ranking", async () => {
      await renderReport(CLASSIFICATION_METRICS);

      const rules = within(screen.getByRole("list", { name: "校準器的參數" })).getAllByRole(
        "listitem",
      );
      expect(rules.map((rule) => rule.textContent)).toEqual([
        "停利 TP：sigmoid，斜率 -0.1228，截距 -1.0089",
      ]);
      expect(screen.getByText(/有類別的斜率是負的/)).toBeTruthy();
    });

    test("shows the realised result of the setups the score ranks highest, without calling it a backtest", async () => {
      await renderReport(CLASSIFICATION_METRICS);

      const section = screen.getByRole("heading", { name: "依分數排序的結果 Selection" })
        .parentElement;
      expect(section?.querySelector("dl")?.textContent).toBe(
        "排序用的分數停利機率 p_tp評估的切分測試 Test全部的樣本數172全部的平均淨 R-0.61 R" +
          "分數與實際淨 R 的等級相關 Spearman-0.1605取分數最高的比例20.0%取出的樣本數35" +
          "取出的平均淨 R（95% 區間）-0.59 R（-1.04 R ～ -0.13 R）" +
          "與全部的差距（95% 區間）+0.01 R（-0.45 R ～ +0.44 R）",
      );
      expect(section?.textContent).toContain("不是回測，也不代表未來的結果");
      expect(section?.textContent).toContain(
        "差距的區間沒有整個大於 0：沒有證據顯示分數高的 Setup 事後的結果比較好。",
      );
    });

    test("says the ranking is backwards when the whole interval of the gap is below zero", async () => {
      const selection = CLASSIFICATION_METRICS.selection;
      if (!selection?.lift) {
        throw new Error("測試資料必須有排序結果的差距");
      }
      await renderReport({
        ...CLASSIFICATION_METRICS,
        selection: {
          ...selection,
          lift: { ...selection.lift, mean: -0.4, low: -0.7, high: -0.1, is_positive: false },
        },
      });

      const section = screen.getByRole("heading", { name: "依分數排序的結果 Selection" })
        .parentElement;
      expect(section?.textContent).toContain(
        "差距的區間整個小於 0：在這段資料上，分數高的 Setup 事後的平均淨 R 反而比全部的低，這個分數的排序方向是反的。",
      );
      expect(section?.textContent).not.toContain("沒有證據顯示");
    });
  });

  describe("a regression model", () => {
    test("puts the model and the baseline side by side for each target", async () => {
      await renderReport(REGRESSION_METRICS);

      expect(headers("各切分的指標")).toEqual([
        "切分",
        "目標",
        "來源",
        "樣本數",
        "實際的平均",
        "預測的平均",
        "MAE",
        "RMSE",
        "R²",
        "Spearman",
      ]);
      expect(tableRows("各切分的指標")).toEqual([
        ["測試 Test", "淨 R realized_r_net", "模型", "172", "-0.6056", "-0.4858", "1.3253", "1.4473", "+0.1521", "+0.4523"],
        ["測試 Test", "淨 R realized_r_net", "基準", "172", "-0.6056", "-0.6192", "1.3014", "1.5719", "-0.0001", "—"],
        ["測試 Test", "持有 K 線數 bars_held", "模型", "172", "+13.0698", "+12.9345", "11.4651", "18.1009", "+0.3032", "+0.4935"],
      ]);
    });

    test("compares each target with the baseline and leaves a missing conclusion blank", async () => {
      await renderReport(REGRESSION_METRICS);

      expect(tableRows("與基準比較")).toEqual([
        [
          "測試 Test",
          "淨 R realized_r_net",
          "+0.3761（-0.0161 ～ +0.8180）",
          "沒有比基準好",
          "-0.0238（-0.1402 ～ +0.1009）",
          "沒有比基準好",
          "-0.0183",
        ],
        [
          "測試 Test",
          "持有 K 線數 bars_held",
          "—",
          "—",
          "+2.9867（+1.4613 ～ +4.4526）",
          "比基準好",
          "+0.2067",
        ],
      ]);
    });

    test("has no calibration section, because it outputs no probabilities", async () => {
      await renderReport(REGRESSION_METRICS);

      expect(screen.queryByRole("heading", { name: "校準 Calibration" })).toBeNull();
      expect(screen.queryByRole("img")).toBeNull();
    });

    test("shows the reason the backend gave when the ranking could not be evaluated", async () => {
      await renderReport(REGRESSION_METRICS);

      expect(screen.getByText("所有樣本的分數都相同，沒有辦法排序")).toBeTruthy();
      expect(screen.queryByText(/差距的區間/)).toBeNull();
    });

    test("describes the baseline by the value it always predicts for each target", async () => {
      await renderReport(REGRESSION_METRICS);

      const baseline = screen.getByRole("heading", { name: "基準 Baseline" }).parentElement;
      expect(baseline?.querySelector("dl")?.textContent).toBe(
        "基準的種類訓練集裡各目標的平均 training_mean配適用的資料訓練 Train" +
          "基準的預測：淨 R realized_r_net-0.6192基準的預測：持有 K 線數 bars_held+13.1362",
      );
    });

    test("says there is no data, and shows no table, when the report has no splits", async () => {
      await renderReport({ ...REGRESSION_METRICS, splits: null });

      expect(screen.getByText("評估報告沒有各切分的指標（沒有資料）。")).toBeTruthy();
      expect(screen.getByText("評估報告沒有與基準的比較（沒有資料）。")).toBeTruthy();
      expect(screen.queryByRole("table")).toBeNull();
    });
  });

  test("says there is no data for every part the report leaves out, instead of showing numbers", async () => {
    await renderReport({
      ...CLASSIFICATION_METRICS,
      sample_counts: null,
      splits: null,
      baseline: null,
      calibration: null,
      selection: null,
    });

    for (const message of [
      "評估報告沒有各切分的樣本數（沒有資料）。",
      "評估報告沒有基準的資訊（沒有資料）。",
      "評估報告沒有各切分的指標（沒有資料）。",
      "評估報告沒有與基準的比較（沒有資料）。",
      "評估報告沒有校準器的資訊（沒有資料）。",
      "評估報告沒有校準曲線（沒有資料）。",
      "評估報告沒有依分數排序的結果（沒有資料）。",
    ]) {
      expect(screen.getByText(message)).toBeTruthy();
    }
    expect(screen.queryByRole("table")).toBeNull();
  });

  test("says a split has no curve when its bins are missing", async () => {
    const report = {
      ...CLASSIFICATION_METRICS,
      splits: {
        test: { uncalibrated: null, calibrated: null, baseline: null, comparison: null },
      },
    };

    await renderReport(report);

    expect(screen.getByText("評估報告沒有測試 Test的校準曲線（沒有資料）。")).toBeTruthy();
  });

  test("says the highest-scored setups did better when the lift is above zero, without promising profit", async () => {
    const selection = CLASSIFICATION_METRICS.selection!;
    const lift = { ...selection.lift!, low: 0.05, is_positive: true };

    await renderReport({ ...CLASSIFICATION_METRICS, selection: { ...selection, lift } });

    expect(screen.getByText(/差距的區間下限大於 0/).textContent).toContain("這不代表可以獲利。");
  });

  test("describes an isotonic calibrator by its number of nodes", async () => {
    const calibration = {
      method: "isotonic",
      fitted_on: "validation",
      parameters: {
        tp: { kind: "isotonic", slope: null, intercept: null, thresholds: [0.1, 0.5], values: [0.2, 0.4] },
      },
    };

    await renderReport({ ...CLASSIFICATION_METRICS, calibration });

    expect(screen.getByRole("list", { name: "校準器的參數" }).textContent).toBe(
      "停利 TP：isotonic，2 個節點",
    );
    expect(screen.queryByText(/有類別的斜率是負的/)).toBeNull();
  });
});
