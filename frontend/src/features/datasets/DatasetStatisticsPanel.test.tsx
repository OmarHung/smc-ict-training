// @vitest-environment happy-dom
import { screen, within, type BoundFunctions, type queries } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test, vi } from "vitest";

import { errorResponse } from "@/test/analysisFixtures";
import { BUILT_VERSION, DATASET_STATISTICS, statisticsPath } from "@/test/datasetFixtures";
import { renderWithProviders } from "@/test/renderWithProviders";
import { stubBackend, successResponse } from "@/test/stubBackend";
import type { DatasetStatistics } from "@/types/dataset";

import { DatasetStatisticsPanel } from "./DatasetStatisticsPanel";

/** `within(...)` 回傳的查詢函式。 */
type Scope = BoundFunctions<typeof queries>;

const VERSION_ID = BUILT_VERSION.id;
const PATH = statisticsPath(VERSION_ID);

const NOT_PERFORMANCE =
  "這是標籤的出現頻率，不是策略績效（每個 Setup 獨立計算，沒有部位管理，也不是回測）。";

async function renderPanel(statistics: DatasetStatistics = DATASET_STATISTICS) {
  stubBackend({ [PATH]: successResponse(statistics) });
  renderWithProviders(<DatasetStatisticsPanel versionId={VERSION_ID} />);
  const panel = within(screen.getByRole("region", { name: "統計 Statistics" }));
  await panel.findByText("整體");
  return panel;
}

function withStatistics(patch: Partial<DatasetStatistics["statistics"]>): DatasetStatistics {
  return { ...DATASET_STATISTICS, statistics: { ...DATASET_STATISTICS.statistics, ...patch } };
}

function tableRows(panel: Scope, name: string): (string | null)[][] {
  const rows = within(panel.getByRole("group", { name })).getAllByRole("row").slice(1);
  return rows.map((row) => within(row).getAllByRole("cell").map((cell) => cell.textContent));
}

function listItems(panel: Scope, name: string): (string | null)[] {
  return within(panel.getByRole("list", { name })).getAllByRole("listitem").map((item) => item.textContent);
}

function item(panel: Scope, label: string): string | null | undefined {
  return panel.getByText(label).nextElementSibling?.textContent;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("DatasetStatisticsPanel", () => {
  test("states prominently that these are label frequencies, not strategy performance", async () => {
    const panel = await renderPanel();

    expect(panel.getByRole("note").textContent).toBe(NOT_PERFORMANCE);
  });

  test("says so even before the numbers arrive", () => {
    stubBackend({ [PATH]: successResponse(DATASET_STATISTICS) });

    renderWithProviders(<DatasetStatisticsPanel versionId={VERSION_ID} />);

    expect(screen.getByRole("note").textContent).toBe(NOT_PERFORMANCE);
    expect(screen.queryAllByRole("cell")).toHaveLength(0);
  });

  test("shows how the outcomes are distributed overall", async () => {
    const panel = await renderPanel();

    const headers = within(panel.getByRole("group", { name: "結果分布" }))
      .getAllByRole("columnheader")
      .map((header) => header.textContent);
    expect(headers).toEqual([
      "分組",
      "項目",
      "樣本",
      "成交",
      "先到停利",
      "先到停損",
      "持有到期",
      "未成交",
      "計畫無效",
      "結果未知",
      "停利比例",
      "平均 R",
      "平均 R（扣成本）",
    ]);
    expect(tableRows(panel, "結果分布")[0]).toEqual([
      "整體",
      "全部",
      "20",
      "16",
      "6",
      "8",
      "2",
      "3",
      "0",
      "1",
      "37.5%",
      "+0.13 R",
      "+0.02 R",
    ]);
  });

  test("breaks the outcomes down by definition, direction, session and market regime", async () => {
    const panel = await renderPanel();

    const groups = tableRows(panel, "結果分布").map(([group, name, samples]) => [group, name, samples]);
    expect(groups).toEqual([
      ["整體", "全部", "20"],
      ["定義", "order_block_retest_1h", "12"],
      ["定義", "sweep_mss_fvg_15m", "8"],
      ["方向", "做多 Long", "12"],
      ["方向", "做空 Short", "8"],
      ["時段", "london", "8"],
      ["時段", "new_york", "12"],
      ["時段", "none", "2"],
      ["趨勢", "bull_trend", "12"],
      ["趨勢", "sideway", "8"],
      ["波動", "high_volatility", "8"],
      ["波動", "normal_volatility", "12"],
    ]);
  });

  test("shows dashes, not zeros, for a group in which nothing was filled", async () => {
    const panel = await renderPanel();

    const unfilled = tableRows(panel, "結果分布").find(([, name]) => name === "none");
    expect(unfilled?.slice(10)).toEqual(["—", "—", "—"]);
  });

  test("shows how many samples each split holds and the period it covers", async () => {
    const panel = await renderPanel();

    expect(tableRows(panel, "切分")).toEqual([
      ["訓練 Train", "14", "11", "36.4%", "2026-06-03 09:00 UTC", "2026-10-18 21:00 UTC"],
      ["驗證 Validation", "3", "3", "33.3%", "2026-10-21 02:00 UTC", "2026-11-20 14:00 UTC"],
      ["測試 Test", "2", "2", "50.0%", "2026-11-23 08:00 UTC", "2026-12-24 19:00 UTC"],
    ]);
    expect(item(panel, "剔除 Purged")).toBe("1 筆");
    expect(item(panel, "未分配 Unassigned")).toBe("0 筆");
    expect(item(panel, "相鄰兩段的間隔 embargo_hours")).toBe("24 小時");
  });

  test("explains why there are no splits when the dataset could not be split", async () => {
    const splits = {
      ...DATASET_STATISTICS.statistics.splits,
      available: false,
      problem: "樣本太少，無法切分",
      train: null,
      validation: null,
      test: null,
    };

    const panel = await renderPanel(withStatistics({ splits }));

    expect(panel.getByText("樣本太少，無法切分")).toBeTruthy();
    expect(panel.queryByRole("group", { name: "切分" })).toBeNull();
  });

  test("still says there are no splits when the backend gave no reason", async () => {
    const splits = {
      ...DATASET_STATISTICS.statistics.splits,
      available: false,
      problem: null,
      train: null,
      validation: null,
      test: null,
    };

    const panel = await renderPanel(withStatistics({ splits }));

    expect(panel.getByText("這個版本沒有切分。")).toBeTruthy();
    expect(panel.queryByRole("group", { name: "切分" })).toBeNull();
  });

  test("shows the class balance and the weights that would even it out", async () => {
    const panel = await renderPanel();

    expect(item(panel, "停利 wins")).toBe("4");
    expect(item(panel, "其他 others")).toBe("7");
    expect(item(panel, "停利占比 win_share")).toBe("36.4%");
    expect(item(panel, "類別權重 class_weights")).toBe("win 1.375 · other 0.786");
  });

  test("shows dashes when there is no class to balance", async () => {
    const class_balance = { wins: 0, others: 0, win_share: null, class_weights: null };

    const panel = await renderPanel(withStatistics({ class_balance }));

    expect(item(panel, "停利占比 win_share")).toBe("—");
    expect(item(panel, "類別權重 class_weights")).toBe("—");
  });

  test("lists the features with missing values and the ones only some definitions have", async () => {
    const panel = await renderPanel();

    expect(item(panel, "特徵數")).toBe("3");
    expect(listItems(panel, "有缺值的特徵")).toEqual(["htf_range_position 5.0%"]);
    expect(listItems(panel, "只有部分定義才有的特徵")).toEqual([
      "cond_liquidity_sweep：sweep_mss_fvg_15m",
    ]);
  });

  test("says so when no feature has a missing value and none is specific to a definition", async () => {
    const features = {
      ...DATASET_STATISTICS.statistics.features,
      missing_ratio: {},
      definition_specific: {},
    };

    const panel = await renderPanel(withStatistics({ features }));

    expect(panel.getByText("沒有任何特徵有缺值。")).toBeTruthy();
    expect(panel.getByText("所有特徵每個定義都有。")).toBeTruthy();
  });

  test("shows how the labels were resolved, most common first", async () => {
    const panel = await renderPanel();

    expect(listItems(panel, "標籤判定方式")).toEqual([
      "單根 K 線 12",
      "小週期 5",
      "保守假設（同一根 K 線，視為停損） 2",
      "沒有成交 1",
    ]);
    expect(item(panel, "有補充說明的標籤 with_notes")).toBe("2");
  });

  test("shows the period the samples cover", async () => {
    const panel = await renderPanel();

    expect(item(panel, "樣本期間")).toBe("2026-06-03 09:00 UTC→ 2026-12-25 14:00 UTC");
  });

  test("shows the backend error and lets the user retry when the statistics cannot be loaded", async () => {
    const user = userEvent.setup();
    const routes = { [PATH]: errorResponse(409, "DATASET_NOT_READY", "這個版本還沒有建好") };
    stubBackend(routes);
    renderWithProviders(<DatasetStatisticsPanel versionId={VERSION_ID} />);
    expect(await screen.findByText("無法取得這個版本的統計")).toBeTruthy();
    expect(screen.getByText("這個版本還沒有建好")).toBeTruthy();
    expect(screen.getByText("DATASET_NOT_READY · HTTP 409")).toBeTruthy();

    routes[PATH] = successResponse(DATASET_STATISTICS);
    await user.click(screen.getByRole("button", { name: "重試" }));

    expect(await screen.findByText("整體")).toBeTruthy();
  });
});
