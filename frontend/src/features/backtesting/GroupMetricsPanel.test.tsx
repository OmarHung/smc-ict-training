// @vitest-environment happy-dom
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test, vi } from "vitest";

import {
  BACKTEST_OPTIONS,
  EXPECTED_R_VARIANT,
  GROUP_METRICS,
  groupMetricsPath,
  IN_SAMPLE_DETAIL,
  IN_SAMPLE_RESULT,
  LR_VARIANT,
  NO_TRADES_RESULT,
  NOT_READY_RESPONSE,
  RAW_GROUP_METRICS,
  RAW_IN_SAMPLE_DETAIL,
  RULE_DETAIL,
  RULE_RESULT,
} from "@/test/backtestFixtures";
import { createQueryTestContext, renderWithProviders } from "@/test/renderWithProviders";
import {
  BACKEND_UNREACHABLE_RESPONSE,
  countRequests,
  stubBackend,
  successResponse,
  type StubResponse,
} from "@/test/stubBackend";
import type { BacktestResult } from "@/types/backtest";

import { GroupMetricsPanel } from "./GroupMetricsPanel";

const RULE_PATH = groupMetricsPath(RULE_DETAIL.id);
const IN_SAMPLE_PATH = groupMetricsPath(IN_SAMPLE_DETAIL.id, EXPECTED_R_VARIANT);
const DIMENSIONS = BACKTEST_OPTIONS.dimensions;
const COST_NOTE = "以下績效皆已扣除交易成本（手續費、滑價與點差、資金費率）。";
const SMALL_SAMPLE_NOTE = /標示「樣本太少」的分組交易不到 30 筆/;
const SESSION_NOTE = "一筆交易可以屬於多個時段，所以各組的筆數加起來可能超過總筆數。";
const SMALL_SAMPLE_MARK = "樣本太少";

type RenderOptions = {
  jobId?: string;
  result?: BacktestResult;
  dimensions?: readonly string[] | null;
};

function stubRuleGroups(response: StubResponse = successResponse(RAW_GROUP_METRICS)) {
  const routes = { [RULE_PATH]: response };
  return { routes, fetchMock: stubBackend(routes) };
}

function renderPanel({
  jobId = RULE_DETAIL.id,
  result = RULE_RESULT,
  dimensions = DIMENSIONS,
}: RenderOptions = {}) {
  return renderWithProviders(
    <GroupMetricsPanel dimensions={dimensions} jobId={jobId} result={result} />,
  );
}

function table(): HTMLElement {
  return screen.getByRole("group", { name: "分組績效" });
}

function headers(): (string | null)[] {
  return within(table())
    .getAllByRole("columnheader")
    .map((header) => header.textContent);
}

function rows(): string[][] {
  return within(table())
    .getAllByRole("row")
    .slice(1)
    .map((row) =>
      within(row)
        .getAllByRole("cell")
        .map((cell) => cell.textContent ?? ""),
    );
}

/** 每一列第一格（分組的名稱，以及緊跟著的「樣本太少」標記）。 */
function groupNames(): string[] {
  return rows().map((row) => row[0] ?? "");
}

/** 可以切換的維度（代碼），依畫面上的順序。 */
function dimensionChoices(): string[] {
  return screen.getAllByRole<HTMLInputElement>("radio").map((radio) => radio.value);
}

function selectedDimension(): string | undefined {
  return screen.getAllByRole<HTMLInputElement>("radio").find((radio) => radio.checked)?.value;
}

/**
 * 策略自己的方向統計（`metrics.long` / `metrics.short`）換成分組績效那一列的形狀：
 * 包含樣本內的那個策略沒有另外存一份分組績效的樣本，用它自己的數字，不借別的策略的。
 */
function directionGroup(key: "long" | "short") {
  const result = RAW_IN_SAMPLE_DETAIL.results.find(
    (candidate) => candidate.variant === EXPECTED_R_VARIANT,
  );
  if (result === undefined) {
    throw new Error("樣本裡沒有包含樣本內的那個策略");
  }
  const stats = result.metrics[key];
  return {
    ...stats,
    dimension: "direction",
    key,
    win_rate_low: stats.win_rate_interval?.low ?? null,
    win_rate_high: stats.win_rate_interval?.high ?? null,
  };
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("GroupMetricsPanel", () => {
  test("asks once for the groups of the strategy and shows no values while they load", () => {
    const { fetchMock } = stubRuleGroups();

    renderPanel();

    expect(countRequests(fetchMock, RULE_PATH)).toBe(1);
    expect(
      screen.getByRole("region", { name: "分組績效 Group Metrics" }).getAttribute("aria-busy"),
    ).toBe("true");
    expect(screen.queryAllByRole("cell")).toEqual([]);
    expect(selectedDimension()).toBe("direction");
  });

  test("offers the dimensions in the order of the backend options and starts on the first breakdown", async () => {
    stubRuleGroups();

    renderPanel();
    await screen.findByText("做多 Long");

    expect(dimensionChoices()).toEqual(DIMENSIONS);
    expect(screen.getByRole("radio", { name: "方向 Direction" })).toBeTruthy();
    expect(selectedDimension()).toBe("direction");
  });

  test("shows the statistics of each group after costs, with the before-cost figures labelled", async () => {
    stubRuleGroups();

    renderPanel();
    await screen.findByText("做多 Long");

    expect(headers()).toEqual([
      "分組",
      "筆數",
      "獲利 / 虧損",
      "勝率",
      "勝率的 95% 信賴區間",
      "淨損益",
      "獲利因子",
      "期望值",
      "平均 R",
      "總 R",
      "平均獲利 R",
      "平均虧損 R",
      "平均持有時間",
      "成本",
      "損益（未扣成本）",
      "平均 R（未扣成本）",
    ]);
    expect(rows()).toEqual([
      [
        "做多 Long",
        "63",
        "23 / 40",
        "36.5%",
        "25.7% ～ 48.9%",
        "-206.58",
        "0.94",
        "-3.28",
        "-0.13 R",
        "-8.32 R",
        "+1.96 R",
        "-1.34 R",
        "4 小時 58 分",
        "754.03",
        "+547.45",
        "+0.12 R",
      ],
      [
        "做空 Short",
        "67",
        "23 / 44",
        "34.3%",
        "24.1% ～ 46.3%",
        "-1,384.89",
        "0.60",
        "-20.67",
        "-0.27 R",
        "-17.80 R",
        "+1.78 R",
        "-1.34 R",
        "4 小時 21 分",
        "817.16",
        "-567.72",
        "+0.02 R",
      ],
    ]);
  });

  test("states that the figures are after trading costs and what the breakdown does not test", async () => {
    stubRuleGroups();

    renderPanel();
    await screen.findByText("做多 Long");

    expect(screen.getByRole("note").textContent).toBe(COST_NOTE);
    expect(
      screen.getByText(
        "分組績效是每個策略各自的統計，沒有另外計算信賴區間來比較模型在某個分組有沒有改善。",
      ),
    ).toBeTruthy();
  });

  test("switches the dimension without asking the backend again", async () => {
    const user = userEvent.setup();
    const { fetchMock } = stubRuleGroups();
    renderPanel();
    await screen.findByText("做多 Long");

    await user.click(screen.getByRole("radio", { name: "標的 Symbol" }));

    expect(groupNames()).toEqual(["BTC-USDT-SWAP", "ETH-USDT-SWAP"]);
    expect(selectedDimension()).toBe("symbol");
    expect(countRequests(fetchMock, RULE_PATH)).toBe(1);
  });

  test("shows the whole strategy as one group under the overall dimension", async () => {
    const user = userEvent.setup();
    stubRuleGroups();
    renderPanel();
    await screen.findByText("做多 Long");

    await user.click(screen.getByRole("radio", { name: "整體 Overall" }));

    expect(rows().map((row) => row.slice(0, 3))).toEqual([["全部交易", "130", "46 / 84"]]);
  });

  test("marks only the groups with too few trades and explains the mark", async () => {
    const user = userEvent.setup();
    stubRuleGroups();
    renderPanel();
    await screen.findByText("做多 Long");

    await user.click(screen.getByRole("radio", { name: "出場原因 Exit reason" }));

    expect(groupNames()).toEqual([
      "停損 Stop loss",
      "停利 Take profit",
      `持有到期 Time limit${SMALL_SAMPLE_MARK}`,
    ]);
    expect(screen.getByText(SMALL_SAMPLE_NOTE).textContent).toContain(
      "不能單看那一組的數字下結論",
    );
  });

  test("has no small-sample mark or note when every group has enough trades", async () => {
    stubRuleGroups();

    renderPanel();
    await screen.findByText("做多 Long");

    expect(screen.queryByText(SMALL_SAMPLE_MARK)).toBeNull();
    expect(screen.queryByText(SMALL_SAMPLE_NOTE)).toBeNull();
  });

  test("marks exactly the groups the backend flagged as a small sample", async () => {
    const user = userEvent.setup();
    stubRuleGroups();
    renderPanel();
    await screen.findByText("做多 Long");

    await user.click(screen.getByRole("radio", { name: "交易時段 Session" }));

    const flagged = GROUP_METRICS.filter((group) => group.dimension === "session").map(
      (group) => group.is_small_sample,
    );
    expect(groupNames().map((name) => name.endsWith(SMALL_SAMPLE_MARK))).toEqual(flagged);
    expect(flagged.filter(Boolean)).toHaveLength(4);
  });

  test("explains that session groups overlap, only while the session dimension is shown", async () => {
    const user = userEvent.setup();
    stubRuleGroups();
    renderPanel();
    await screen.findByText("做多 Long");
    expect(screen.queryByText(SESSION_NOTE)).toBeNull();

    await user.click(screen.getByRole("radio", { name: "交易時段 Session" }));

    expect(screen.getByText(SESSION_NOTE)).toBeTruthy();
    expect(groupNames()).toContain(`不在任何時段${SMALL_SAMPLE_MARK}`);
  });

  test("shows a dash, not zero, for statistics a group cannot have", async () => {
    const user = userEvent.setup();
    stubRuleGroups();
    renderPanel();
    await screen.findByText("做多 Long");

    await user.click(screen.getByRole("radio", { name: "出場原因 Exit reason" }));

    const [stopLoss, takeProfit] = rows();
    // 全部停損的那一組沒有獲利的交易；全部停利的那一組沒有虧損，獲利因子也算不出來。
    expect(stopLoss?.[10]).toBe("—");
    expect(takeProfit?.[6]).toBe("—");
    expect(takeProfit?.[11]).toBe("—");
    expect(takeProfit?.[5]).toBe("+4,921.90");
  });

  test("falls back to the dimensions in the response when the options are not known", async () => {
    stubRuleGroups();

    renderPanel({ dimensions: null });

    expect(screen.queryByRole("radio")).toBeNull();
    await screen.findByText("silver_bullet_5m");
    expect(dimensionChoices()).toEqual([
      "definition",
      "direction",
      "exit_reason",
      "month",
      "overall",
      "session",
      "symbol",
      "trend",
      "volatility",
    ]);
    expect(selectedDimension()).toBe("definition");
    expect(rows()).toHaveLength(6);
  });

  test("says a dimension has no trades when the backend sent no group for it", async () => {
    stubRuleGroups();

    renderPanel({ dimensions: ["overall", "weekday", "direction"] });

    expect(await screen.findByText("這個維度沒有任何交易。")).toBeTruthy();
    expect(screen.getByRole("radio", { name: "weekday" })).toBeTruthy();
    expect(screen.queryByRole("group", { name: "分組績效" })).toBeNull();
  });

  test("marks a strategy that traded in-sample and leaves its profits uncoloured", async () => {
    const fetchMock = stubBackend({
      [IN_SAMPLE_PATH]: successResponse([directionGroup("long"), directionGroup("short")]),
    });

    renderPanel({ jobId: IN_SAMPLE_DETAIL.id, result: IN_SAMPLE_RESULT });

    expect(await screen.findByText("含樣本內 135 / 183 筆：績效高估")).toBeTruthy();
    await screen.findByText("做多 Long");
    expect(countRequests(fetchMock, IN_SAMPLE_PATH)).toBe(1);
    expect(rows().map((row) => [row[0], row[1], row[2], row[5]])).toEqual([
      ["做多 Long", "88", "63 / 25", "+11,855.39"],
      ["做空 Short", "95", "66 / 29", "+11,161.72"],
    ]);
    const profit = screen.getByText("+11,855.39");
    expect(profit.className).toContain("text-ink");
    expect(profit.className).not.toContain("text-positive-ink");
  });

  test("does not mark a strategy without in-sample trades", async () => {
    stubRuleGroups();

    renderPanel();
    await screen.findByText("做多 Long");

    expect(screen.queryByText(/績效高估/)).toBeNull();
  });

  test("says a strategy that never traded has no groups", async () => {
    stubBackend({
      [groupMetricsPath(IN_SAMPLE_DETAIL.id, LR_VARIANT)]: successResponse([]),
    });

    renderPanel({ jobId: IN_SAMPLE_DETAIL.id, result: NO_TRADES_RESULT });

    expect(await screen.findByText("這個策略沒有任何交易，沒有分組績效。")).toBeTruthy();
    expect(screen.queryByRole("radio")).toBeNull();
    expect(screen.queryByRole("group", { name: "分組績效" })).toBeNull();
  });

  test("says the backend sent no groups for a strategy that did trade", async () => {
    stubRuleGroups(successResponse([]));

    renderPanel();

    expect(await screen.findByText("後端沒有回報這個策略的分組績效。")).toBeTruthy();
    expect(screen.queryByRole("group", { name: "分組績效" })).toBeNull();
  });

  test("reports the backend error instead of a table when the backtest has no results yet", async () => {
    stubRuleGroups(NOT_READY_RESPONSE);

    renderPanel();

    expect(await screen.findByText("無法取得分組績效")).toBeTruthy();
    expect(screen.getByText("BACKTEST_NOT_READY · HTTP 409")).toBeTruthy();
    expect(screen.queryByRole("group", { name: "分組績效" })).toBeNull();
  });

  test("shows the groups after a retry succeeds", async () => {
    const user = userEvent.setup();
    const { routes, fetchMock } = stubRuleGroups(BACKEND_UNREACHABLE_RESPONSE);
    renderPanel();
    await screen.findByText("無法取得分組績效");
    routes[RULE_PATH] = successResponse(RAW_GROUP_METRICS);

    await user.click(screen.getByRole("button", { name: "重試" }));

    expect(await screen.findByText("做多 Long")).toBeTruthy();
    expect(countRequests(fetchMock, RULE_PATH)).toBe(2);
  });

  test("keeps the groups and says they are stale when a refresh fails", async () => {
    const { routes } = stubRuleGroups();
    const { queryClient, wrapper } = createQueryTestContext();
    render(
      <GroupMetricsPanel dimensions={DIMENSIONS} jobId={RULE_DETAIL.id} result={RULE_RESULT} />,
      { wrapper },
    );
    await screen.findByText("做多 Long");
    routes[RULE_PATH] = BACKEND_UNREACHABLE_RESPONSE;

    await queryClient.refetchQueries();

    await waitFor(() =>
      expect(screen.getByText(/無法更新，顯示的是先前取得的資料/).textContent).toContain(
        "BACKEND_UNREACHABLE",
      ),
    );
    expect(groupNames()).toEqual(["做多 Long", "做空 Short"]);
  });
});
