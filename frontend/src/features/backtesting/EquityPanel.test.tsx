// @vitest-environment happy-dom
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import {
  EQUITY_POINTS,
  equityPath,
  EXPECTED_R_VARIANT,
  IN_SAMPLE_DETAIL,
  IN_SAMPLE_RESULT,
  NO_TRADES_RESULT,
  NOT_READY_RESPONSE,
  RAW_EQUITY,
  RULE_DETAIL,
  RULE_RESULT,
  UNKNOWN_VARIANT_RESPONSE,
} from "@/test/backtestFixtures";
import {
  fakeEquityCharts,
  latestFakeEquityChart,
  resetFakeEquityCharts,
} from "@/test/fakeEquityChart";
import { createQueryTestContext, renderWithProviders } from "@/test/renderWithProviders";
import {
  BACKEND_UNREACHABLE_RESPONSE,
  countRequests,
  stubBackend,
  successResponse,
  type StubResponse,
} from "@/test/stubBackend";
import type { BacktestResult } from "@/types/backtest";

import { toEquitySeriesData } from "./equityChartData";
import { EquityPanel } from "./EquityPanel";

vi.mock("./equityChartInstance", () => import("@/test/fakeEquityChart"));

const RULE_EQUITY_PATH = equityPath(RULE_DETAIL.id);
const IN_SAMPLE_EQUITY_PATH = equityPath(IN_SAMPLE_DETAIL.id, EXPECTED_R_VARIANT);
const RULE_CHART = "純規則策略 的權益曲線與回撤";
const COST_NOTE = "權益已扣除交易成本（手續費、滑價與點差、資金費率）。";
const NO_TRADES_MESSAGE = /這個策略沒有任何交易，沒有權益曲線可以畫/;
const TOO_FEW_POINTS = "後端回傳的資料點不到 2 個，沒有足夠的資料點可以畫出權益曲線。";

function stubRuleEquity(response: StubResponse = successResponse(RAW_EQUITY)) {
  const routes = { [RULE_EQUITY_PATH]: response };
  return { routes, fetchMock: stubBackend(routes) };
}

function renderRulePanel(result: BacktestResult = RULE_RESULT) {
  return renderWithProviders(<EquityPanel jobId={RULE_DETAIL.id} result={result} />);
}

beforeEach(() => {
  resetFakeEquityCharts();
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("EquityPanel", () => {
  test("draws the equity, the lowest equity and the drawdown the backend sent", async () => {
    stubRuleEquity();

    renderRulePanel();

    expect(await screen.findByRole("group", { name: RULE_CHART })).toBeTruthy();
    const expected = toEquitySeriesData(EQUITY_POINTS);
    const chart = latestFakeEquityChart();
    expect(chart.setEquity).toHaveBeenCalledExactlyOnceWith(expected.equity);
    expect(chart.setEquityLow).toHaveBeenCalledExactlyOnceWith(expected.equityLow);
    expect(chart.setDrawdown).toHaveBeenCalledExactlyOnceWith(expected.drawdown);
  });

  test("says in words where the curve starts, ends and how deep it fell", async () => {
    stubRuleEquity();

    renderRulePanel();

    const facts = (await screen.findAllByRole("term")).map((term) => [
      term.textContent,
      term.nextElementSibling?.textContent,
    ]);
    expect(facts).toEqual([
      ["期初權益", "10,000.00"],
      ["期末權益", "8,408.53"],
      ["最低權益", "8,408.53"],
      ["最深回撤", "20.83%"],
      ["第一個時間點", "2026-01-15 00:00 UTC"],
      ["最後一個時間點", "2026-12-25 00:00 UTC"],
      ["資料點數", "7"],
    ]);
  });

  test("states next to the chart that the equity is after trading costs", async () => {
    stubRuleEquity();

    renderRulePanel();

    await screen.findByRole("group", { name: RULE_CHART });
    expect(screen.getByText(COST_NOTE)).toBeTruthy();
  });

  test("warns instead when the backend says the costs were not deducted", async () => {
    stubRuleEquity();

    renderRulePanel({ ...RULE_RESULT, costs_included: false });

    await screen.findByRole("group", { name: RULE_CHART });
    expect(
      screen.getByText("後端回報這份績效沒有扣除交易成本：不能當作績效的預期。"),
    ).toBeTruthy();
    expect(screen.queryByText(COST_NOTE)).toBeNull();
  });

  test("explains the three series and how the curve is compressed", async () => {
    stubRuleEquity();

    renderRulePanel();

    await screen.findByRole("group", { name: RULE_CHART });
    expect(screen.getByText(/上方的實線是權益（含未實現損益）/).textContent).toContain(
      "權益從先前高點跌掉的比例",
    );
    expect(screen.getByText(/曲線最多壓縮成約 2,000/)).toBeTruthy();
  });

  test("asks for the curve of the strategy that is selected", async () => {
    const fetchMock = stubBackend({ [IN_SAMPLE_EQUITY_PATH]: successResponse(RAW_EQUITY) });

    renderWithProviders(<EquityPanel jobId={IN_SAMPLE_DETAIL.id} result={IN_SAMPLE_RESULT} />);

    await screen.findByRole("group", { name: `${IN_SAMPLE_RESULT.label} 的權益曲線與回撤` });
    expect(countRequests(fetchMock, IN_SAMPLE_EQUITY_PATH)).toBe(1);
  });

  test("marks the curve of a strategy that traded inside the period the model had seen", async () => {
    stubBackend({ [IN_SAMPLE_EQUITY_PATH]: successResponse(RAW_EQUITY) });

    renderWithProviders(<EquityPanel jobId={IN_SAMPLE_DETAIL.id} result={IN_SAMPLE_RESULT} />);

    expect(await screen.findByText("含樣本內 135 / 183 筆：績效高估")).toBeTruthy();
  });

  test("does not mark a curve that has no in-sample trades", async () => {
    stubRuleEquity();

    renderRulePanel();

    await screen.findByRole("group", { name: RULE_CHART });
    expect(screen.queryByText(/績效高估/)).toBeNull();
  });

  test("draws nothing and asks for nothing when the strategy never traded", () => {
    const fetchMock = stubBackend({});

    renderWithProviders(<EquityPanel jobId={IN_SAMPLE_DETAIL.id} result={NO_TRADES_RESULT} />);

    expect(screen.getByText(NO_TRADES_MESSAGE)).toBeTruthy();
    expect(screen.queryByRole("group")).toBeNull();
    expect(fakeEquityCharts()).toHaveLength(0);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  test.each([
    ["a single point", RAW_EQUITY.slice(0, 1)],
    ["no points at all", []],
  ])("does not draw a chart from %s", async (_label, points) => {
    stubRuleEquity(successResponse(points));

    renderRulePanel();

    expect(await screen.findByText(TOO_FEW_POINTS)).toBeTruthy();
    expect(fakeEquityCharts()).toHaveLength(0);
    expect(screen.queryByRole("term")).toBeNull();
  });

  test("says it is loading and shows no figures until the curve arrives", async () => {
    stubRuleEquity();

    renderRulePanel();

    expect(screen.getByRole("status").textContent).toBe("正在讀取權益曲線…");
    expect(screen.getByRole("region").getAttribute("aria-busy")).toBe("true");
    expect(fakeEquityCharts()).toHaveLength(0);
    await screen.findByRole("group", { name: RULE_CHART });
    expect(screen.getByRole("region").getAttribute("aria-busy")).toBe("false");
  });

  test("reports the backend error instead of a chart when the backtest has no results yet", async () => {
    stubRuleEquity(NOT_READY_RESPONSE);

    renderRulePanel();

    expect(await screen.findByText("無法取得權益曲線")).toBeTruthy();
    expect(screen.getByText("BACKTEST_NOT_READY · HTTP 409")).toBeTruthy();
    expect(fakeEquityCharts()).toHaveLength(0);
  });

  test("reports a strategy the backtest does not have", async () => {
    stubRuleEquity(UNKNOWN_VARIANT_RESPONSE);

    renderRulePanel();

    expect(await screen.findByText("NOT_FOUND · HTTP 404")).toBeTruthy();
    expect(
      screen.getByText("回測 4a29195b-10bb-4fb4-a106-939f2b25c50f 沒有名為 nope 的策略"),
    ).toBeTruthy();
  });

  test("draws the curve after a retry succeeds", async () => {
    const user = userEvent.setup();
    const { routes, fetchMock } = stubRuleEquity(BACKEND_UNREACHABLE_RESPONSE);
    renderRulePanel();
    await screen.findByText("無法取得權益曲線");
    routes[RULE_EQUITY_PATH] = successResponse(RAW_EQUITY);

    await user.click(screen.getByRole("button", { name: "重試" }));

    expect(await screen.findByRole("group", { name: RULE_CHART })).toBeTruthy();
    expect(countRequests(fetchMock, RULE_EQUITY_PATH)).toBe(2);
  });

  test("keeps the curve and says it is stale when a refresh fails", async () => {
    const { routes } = stubRuleEquity();
    const { queryClient, wrapper } = createQueryTestContext();
    render(<EquityPanel jobId={RULE_DETAIL.id} result={RULE_RESULT} />, { wrapper });
    await screen.findByRole("group", { name: RULE_CHART });
    routes[RULE_EQUITY_PATH] = BACKEND_UNREACHABLE_RESPONSE;

    await queryClient.refetchQueries();

    await waitFor(() =>
      expect(screen.getByText(/無法更新，顯示的是先前取得的資料/).textContent).toContain(
        "BACKEND_UNREACHABLE",
      ),
    );
    expect(screen.getByRole("group", { name: RULE_CHART })).toBeTruthy();
    expect(latestFakeEquityChart().setEquity).toHaveBeenCalledOnce();
  });

  test("removes the chart when the panel goes away", async () => {
    stubRuleEquity();
    const { unmount } = renderRulePanel();
    await screen.findByRole("group", { name: RULE_CHART });
    const chart = latestFakeEquityChart();

    unmount();

    expect(chart.remove).toHaveBeenCalledOnce();
  });
});
