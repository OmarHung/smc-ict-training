// @vitest-environment happy-dom
import { screen, waitFor, within, type BoundFunctions, type queries } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test, vi } from "vitest";

import { errorResponse } from "@/test/analysisFixtures";
import {
  BUILT_VERSION,
  LONG_SAMPLE,
  metaResponse,
  SAMPLES,
  SAMPLES_META,
  samplesPath,
  UNFILLED_SAMPLE,
} from "@/test/datasetFixtures";
import { renderWithProviders } from "@/test/renderWithProviders";
import { countRequests, stubBackend, type StubResponse } from "@/test/stubBackend";
import type { Sample } from "@/types/dataset";

import { DatasetSamplesPanel } from "./DatasetSamplesPanel";

/** `within(...)` 回傳的查詢函式。 */
type Scope = BoundFunctions<typeof queries>;

const VERSION_ID = BUILT_VERSION.id;
const FIRST_PAGE = samplesPath(VERSION_ID);
const SECOND_PAGE = samplesPath(VERSION_ID, "limit=25&offset=25");
const TRAIN_ONLY = samplesPath(VERSION_ID, "limit=25&offset=0&split=train");

const TOTAL = 60;

/** 滿滿一頁的樣本，每一筆的 `setup_id` 都不同。 */
function fullPage(prefix: string): Sample[] {
  return Array.from({ length: 25 }, (_, index) => ({
    ...LONG_SAMPLE,
    setup_id: `${prefix}-${index}`,
  }));
}

const PAGED_ROUTES: Record<string, StubResponse> = {
  [FIRST_PAGE]: metaResponse(fullPage("first"), { total: TOTAL, limit: 25, offset: 0 }),
  [SECOND_PAGE]: metaResponse(fullPage("second"), { total: TOTAL, limit: 25, offset: 25 }),
  [TRAIN_ONLY]: metaResponse([LONG_SAMPLE], { total: 1, limit: 25, offset: 0 }),
};

function renderPanel(routes: Record<string, StubResponse> = { [FIRST_PAGE]: metaResponse(SAMPLES, SAMPLES_META) }) {
  const fetchMock = stubBackend(routes);
  renderWithProviders(<DatasetSamplesPanel version={BUILT_VERSION} />);
  return { fetchMock, panel: within(screen.getByRole("region", { name: "樣本 Samples" })) };
}

function dataRows(panel: Scope): HTMLElement[] {
  return within(panel.getByRole("group", { name: "樣本" })).getAllByRole("row").slice(1);
}

function cellTexts(row: HTMLElement): (string | null)[] {
  return within(row).getAllByRole("cell").map((cell) => cell.textContent);
}

function item(scope: Scope, label: string): string | null | undefined {
  return scope.getByText(label).nextElementSibling?.textContent;
}

function button(panel: Scope, name: string): HTMLButtonElement {
  return panel.getByRole<HTMLButtonElement>("button", { name });
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("DatasetSamplesPanel", () => {
  test("shows when each setup formed, its plan, its outcome and the split it belongs to", async () => {
    const { panel } = renderPanel();
    await panel.findByText("第 1–2 筆，共 2 筆");

    expect(dataRows(panel).map(cellTexts)).toEqual([
      [
        "2026-12-25 13:00 UTC",
        "BTC-USDT-SWAP1H",
        "order_block_retest_1h",
        "做多 Long",
        "49,000",
        "48,960",
        "49,080",
        "先到停利 TP first",
        "+2.00 R",
        "訓練 Train",
        "展開",
      ],
      [
        "2026-12-25 14:00 UTC",
        "BTC-USDT-SWAP1H",
        "ote_entry_1h",
        "做空 Short",
        "49,060",
        "49,100",
        "48,980",
        "未成交取消 Cancelled",
        "—",
        "驗證 Validation",
        "展開",
      ],
    ]);
  });

  test("shows placeholders and no values before the first page arrives", () => {
    const { panel } = renderPanel();

    expect(panel.queryAllByRole("cell").every((cell) => cell.textContent === "")).toBe(true);
    expect(panel.queryByText(/共 \d+ 筆/)).toBeNull();
  });

  test("says which rows are shown out of how many, with nowhere to page to when they all fit", async () => {
    const { panel } = renderPanel();

    expect(await panel.findByText("第 1–2 筆，共 2 筆")).toBeTruthy();
    expect(button(panel, "上一頁").disabled).toBe(true);
    expect(button(panel, "下一頁").disabled).toBe(true);
  });

  test("asks the backend for the next page, and comes back to the previous one", async () => {
    const user = userEvent.setup();
    const { fetchMock, panel } = renderPanel(PAGED_ROUTES);
    expect(await panel.findByText("第 1–25 筆，共 60 筆")).toBeTruthy();

    await user.click(button(panel, "下一頁"));

    expect(await panel.findByText("第 26–50 筆，共 60 筆")).toBeTruthy();
    expect(countRequests(fetchMock, SECOND_PAGE)).toBe(1);
    expect(button(panel, "上一頁").disabled).toBe(false);

    await user.click(button(panel, "上一頁"));

    expect(await panel.findByText("第 1–25 筆，共 60 筆")).toBeTruthy();
    expect(button(panel, "上一頁").disabled).toBe(true);
  });

  test("asks the backend to filter, and starts again from the first page", async () => {
    const user = userEvent.setup();
    const { fetchMock, panel } = renderPanel(PAGED_ROUTES);
    await panel.findByText("第 1–25 筆，共 60 筆");
    await user.click(button(panel, "下一頁"));
    await panel.findByText("第 26–50 筆，共 60 筆");

    await user.selectOptions(panel.getByLabelText("切分"), "train");

    expect(await panel.findByText("第 1–1 筆，共 1 筆")).toBeTruthy();
    expect(countRequests(fetchMock, TRAIN_ONLY)).toBe(1);
    expect(dataRows(panel)).toHaveLength(1);
  });

  test("shows every sample again when a filter is set back to all", async () => {
    const user = userEvent.setup();
    const { panel } = renderPanel(PAGED_ROUTES);
    await panel.findByText("第 1–25 筆，共 60 筆");
    await user.selectOptions(panel.getByLabelText("切分"), "train");
    await panel.findByText("第 1–1 筆，共 1 筆");

    await user.selectOptions(panel.getByLabelText("切分"), "");

    expect(await panel.findByText("第 1–25 筆，共 60 筆")).toBeTruthy();
    expect(panel.getByLabelText<HTMLSelectElement>("切分").value).toBe("");
  });

  test("can filter by split, outcome, direction and definition at once", async () => {
    const user = userEvent.setup();
    const filtered = samplesPath(
      VERSION_ID,
      "limit=25&offset=0&definition=order_block_retest_1h&direction=long&split=train&outcome=tp_first",
    );
    const answer = metaResponse([LONG_SAMPLE], { total: 1, limit: 25, offset: 0 });
    const routes = new Proxy<Record<string, StubResponse>>({}, { get: () => answer });
    const { fetchMock, panel } = renderPanel(routes);
    await panel.findByText("第 1–1 筆，共 1 筆");

    await user.selectOptions(panel.getByLabelText("切分"), "train");
    await user.selectOptions(panel.getByLabelText("結果"), "tp_first");
    await user.selectOptions(panel.getByLabelText("方向"), "long");
    await user.selectOptions(panel.getByLabelText("定義"), "order_block_retest_1h");

    await waitFor(() => expect(countRequests(fetchMock, filtered)).toBe(1));
  });

  test("offers the definitions of this version, and every split, outcome and direction", () => {
    const { panel } = renderPanel();

    const options = (label: string) =>
      within(panel.getByLabelText(label)).getAllByRole("option").map((option) => option.textContent);
    expect(options("定義")).toEqual(["全部", "order_block_retest_1h", "sweep_mss_fvg_15m"]);
    expect(options("切分")).toEqual(["全部", "訓練 Train", "驗證 Validation", "測試 Test", "剔除 Purged"]);
    expect(options("方向")).toEqual(["全部", "做多 Long", "做空 Short"]);
    expect(options("結果")).toEqual([
      "全部",
      "先到停利 TP first",
      "先到停損 SL first",
      "持有到期 Time expired",
      "未成交取消 Cancelled",
      "計畫無效 Invalid",
      "結果未知 Incomplete",
    ]);
  });

  test("says so when the version has no sample at all", async () => {
    const { panel } = renderPanel({
      [FIRST_PAGE]: metaResponse([], { total: 0, limit: 25, offset: 0 }),
    });

    expect(await panel.findByText("這個版本沒有任何樣本。")).toBeTruthy();
    expect(panel.getByText("共 0 筆")).toBeTruthy();
  });

  test("says so, and keeps the filters, when nothing matches them", async () => {
    const user = userEvent.setup();
    const { panel } = renderPanel({
      [FIRST_PAGE]: metaResponse(SAMPLES, SAMPLES_META),
      [TRAIN_ONLY]: metaResponse([], { total: 0, limit: 25, offset: 0 }),
    });
    await panel.findByText("第 1–2 筆，共 2 筆");

    await user.selectOptions(panel.getByLabelText("切分"), "train");

    expect(await panel.findByText("沒有符合條件的樣本。")).toBeTruthy();
    expect(panel.getByLabelText<HTMLSelectElement>("切分").value).toBe("train");
  });

  test("shows the backend error, keeps the filters and lets the user retry", async () => {
    const user = userEvent.setup();
    const routes = { [FIRST_PAGE]: errorResponse(409, "DATASET_NOT_READY", "這個版本還沒有建好") };
    const { panel } = renderPanel(routes);
    expect(await panel.findByText("無法取得這個版本的樣本")).toBeTruthy();
    expect(panel.getByText("DATASET_NOT_READY · HTTP 409")).toBeTruthy();
    expect(panel.getByLabelText("切分")).toBeTruthy();

    routes[FIRST_PAGE] = metaResponse(SAMPLES, SAMPLES_META);
    await user.click(button(panel, "重試"));

    expect(await panel.findByText("第 1–2 筆，共 2 筆")).toBeTruthy();
  });
});

describe("DatasetSamplesPanel sample detail", () => {
  async function expandFirst() {
    const user = userEvent.setup();
    const { panel } = renderPanel();
    await panel.findByText("第 1–2 筆，共 2 筆");
    await user.click(panel.getAllByRole("button", { name: "展開" })[0]);
    const detail = within(panel.getByRole("region", { name: `樣本 ${LONG_SAMPLE.setup_id} 的明細` }));
    return { user, panel, detail };
  }

  test("shows the plan, the context, the conditions and the features known when the setup formed", async () => {
    const { detail } = await expandFirst();

    const known = within(detail.getByRole("region", { name: "成立當下已知" }));
    expect(item(known, "進場區域 Entry Zone")).toBe("48,990 – 49,010");
    expect(item(known, "成立時價格 reference_price")).toBe("49,005");
    expect(item(known, "風報比 RR")).toBe("2");
    expect(item(known, "HTF Bias")).toBe("bullish");
    expect(item(known, "成立的加分條件 optional_met")).toBe("in_killzone");
    expect(item(known, "htf_bias_aligned")).toBe("成立");
    expect(item(known, "news_window")).toBe("不成立");
    expect(item(known, "atr_ratio")).toBe("1.25");
    expect(item(known, "cond_liquidity_sweep")).toBe("—");
    expect(known.getByText("特徵 Features（feature_version 1.0.0）")).toBeTruthy();
  });

  test("keeps the label apart and marks it as something that happened after the setup formed", async () => {
    const { detail } = await expandFirst();

    const known = within(detail.getByRole("region", { name: "成立當下已知" }));
    const hindsight = within(
      detail.getByRole("region", { name: "成立之後才發生的結果（事後資訊）" }),
    );
    expect(item(hindsight, "結果 outcome")).toBe("先到停利 TP first");
    expect(item(hindsight, "R realized_r")).toBe("+2.00 R");
    expect(item(hindsight, "判定依據 resolution")).toBe("單根 K 線");
    expect(item(hindsight, "切分 split")).toBe("訓練 Train");
    expect(
      hindsight.getByText(
        "這些都是 Setup 成立之後才發生的事，只能當作訓練目標或事後檢視，不能當作特徵。",
      ),
    ).toBeTruthy();
    expect(known.queryByText("結果 outcome")).toBeNull();
    expect(known.queryByText("R realized_r")).toBeNull();
  });

  test("hides the detail again when the row is collapsed", async () => {
    const { user, panel } = await expandFirst();

    await user.click(button(panel, "收合"));

    expect(panel.queryByRole("region", { name: /的明細$/ })).toBeNull();
    expect(panel.getAllByRole("button", { name: "展開" })).toHaveLength(2);
  });

  test("uses dashes in the row, and says what is missing, for a sample without label, conditions or features", async () => {
    const user = userEvent.setup();
    const bare: Sample = {
      ...LONG_SAMPLE,
      setup_id: "bare-sample",
      label: null,
      conditions: {},
      features: {},
    };
    const { panel } = renderPanel({
      [FIRST_PAGE]: metaResponse([bare], { total: 1, limit: 25, offset: 0 }),
    });
    await panel.findByText("第 1–1 筆，共 1 筆");

    expect(cellTexts(dataRows(panel)[0]).slice(7, 10)).toEqual(["—", "—", "—"]);
    await user.click(button(panel, "展開"));

    const detail = within(panel.getByRole("region", { name: "樣本 bare-sample 的明細" }));
    expect(detail.getByText("這筆樣本沒有條件的紀錄。")).toBeTruthy();
    expect(detail.getByText("這筆樣本沒有特徵。")).toBeTruthy();
    expect(detail.getByText("這筆樣本沒有標籤。")).toBeTruthy();
  });

  test("uses a dash for the split of a sample that was not assigned to one", async () => {
    const label = LONG_SAMPLE.label;
    const unassigned: Sample = {
      ...LONG_SAMPLE,
      label: label === null ? null : { ...label, split: null },
    };
    const { panel } = renderPanel({
      [FIRST_PAGE]: metaResponse([unassigned], { total: 1, limit: 25, offset: 0 }),
    });
    await panel.findByText("第 1–1 筆，共 1 筆");

    expect(cellTexts(dataRows(panel)[0]).slice(7, 10)).toEqual(["先到停利 TP first", "+2.00 R", "—"]);
  });

  test("shows the reason a sample was never filled", async () => {
    const user = userEvent.setup();
    const { panel } = renderPanel();
    await panel.findByText("第 1–2 筆，共 2 筆");

    await user.click(panel.getAllByRole("button", { name: "展開" })[1]);

    const detail = within(panel.getByRole("region", { name: `樣本 ${UNFILLED_SAMPLE.setup_id} 的明細` }));
    expect(item(detail, "補充說明 notes")).toBe("到期前價格沒有回到進場區域");
    expect(item(detail, "判定依據 resolution")).toBe("沒有成交");
  });
});
