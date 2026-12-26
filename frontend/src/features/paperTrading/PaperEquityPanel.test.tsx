// @vitest-environment happy-dom
import { act, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { toEquitySeriesData } from "@/features/backtesting/equityChartData";
import type { PaperPollInterval } from "@/hooks/usePaperTrading";
import {
  fakeEquityCharts,
  latestFakeEquityChart,
  resetFakeEquityCharts,
} from "@/test/fakeEquityChart";
import { PAPER_EQUITY, paperLedgerPath, RAW_PAPER_EQUITY, RUNNING_ID } from "@/test/paperFixtures";
import { renderWithProviders } from "@/test/renderWithProviders";
import {
  BACKEND_UNREACHABLE_RESPONSE,
  countRequests,
  stubBackend,
  successResponse,
  type StubResponse,
} from "@/test/stubBackend";

import { PaperEquityPanel } from "./PaperEquityPanel";

vi.mock("@/features/backtesting/equityChartInstance", () => import("@/test/fakeEquityChart"));

const PATH = paperLedgerPath("equity");
const CHART = "paper-silver-bullet 的權益曲線與回撤";
const POLL_MS = 30_000;
const TOO_FEW_POINTS =
  "還沒有資料：後端回傳的資料點不到 2 個，沒有足夠的資料點可以畫出權益曲線。";

function renderPanel(
  response: StubResponse = successResponse(RAW_PAPER_EQUITY),
  pollInterval: PaperPollInterval = false,
) {
  const routes = { [PATH]: response };
  const fetchMock = stubBackend(routes);
  renderWithProviders(
    <PaperEquityPanel name="paper-silver-bullet" pollInterval={pollInterval} sessionId={RUNNING_ID} />,
  );
  return { routes, fetchMock };
}

beforeEach(() => {
  resetFakeEquityCharts();
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("PaperEquityPanel", () => {
  test("says it is loading and draws nothing before the curve arrives", () => {
    const { fetchMock } = renderPanel();

    expect(screen.getByRole("status").textContent).toBe("正在讀取權益曲線…");
    expect(fakeEquityCharts()).toHaveLength(0);
    expect(countRequests(fetchMock, PATH)).toBe(1);
  });

  test("draws the equity, the lowest equity and the drawdown the backend sent", async () => {
    renderPanel();

    expect(await screen.findByRole("group", { name: CHART })).toBeTruthy();
    const expected = toEquitySeriesData(PAPER_EQUITY);
    const chart = latestFakeEquityChart();
    expect(chart.setEquity).toHaveBeenCalledExactlyOnceWith(expected.equity);
    expect(chart.setEquityLow).toHaveBeenCalledExactlyOnceWith(expected.equityLow);
    expect(chart.setDrawdown).toHaveBeenCalledExactlyOnceWith(expected.drawdown);
  });

  test("says in words where the curve starts, ends and how deep it fell", async () => {
    renderPanel();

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

  test("states that the equity is after costs and only up to the processed moment", async () => {
    renderPanel();
    await screen.findByRole("group", { name: CHART });

    expect(screen.getByRole("note").textContent).toBe(
      "模擬交易的權益已扣除交易成本（手續費、滑價與點差、資金費率）；曲線只畫到帳戶處理到的那一刻，不是即時的權益。",
    );
  });

  test("explains the three series", async () => {
    renderPanel();
    await screen.findByRole("group", { name: CHART });

    expect(screen.getByText(/上方的實線是權益（含未實現損益）/)).toBeTruthy();
  });

  test.each([
    ["no points", []],
    ["a single point", RAW_PAPER_EQUITY.slice(0, 1)],
  ])("says there is no data yet, without a chart, when the backend sent %s", async (_label, points) => {
    renderPanel(successResponse(points));

    expect(await screen.findByText(TOO_FEW_POINTS)).toBeTruthy();
    expect(screen.getByRole("status").textContent).toBe(TOO_FEW_POINTS);
    expect(fakeEquityCharts()).toHaveLength(0);
    expect(screen.queryAllByRole("term")).toEqual([]);
  });

  test("shows the error and retries when the curve cannot be loaded", async () => {
    const user = userEvent.setup();
    const { routes } = renderPanel(BACKEND_UNREACHABLE_RESPONSE);
    expect(await screen.findByText("無法取得權益曲線")).toBeTruthy();
    expect(fakeEquityCharts()).toHaveLength(0);

    routes[PATH] = successResponse(RAW_PAPER_EQUITY);
    await user.click(screen.getByRole("button", { name: "重試" }));

    expect(await screen.findByRole("group", { name: CHART })).toBeTruthy();
  });

  test("redraws with the new points while the account is in progress", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const { routes, fetchMock } = renderPanel(successResponse(RAW_PAPER_EQUITY), POLL_MS);
    await screen.findByRole("group", { name: CHART });

    const shorter = RAW_PAPER_EQUITY.slice(0, 3);
    routes[PATH] = successResponse(shorter);
    await act(() => vi.advanceTimersByTimeAsync(POLL_MS));

    expect(await screen.findByText("3")).toBeTruthy();
    expect(countRequests(fetchMock, PATH)).toBe(2);
    expect(latestFakeEquityChart().setEquity).toHaveBeenCalledTimes(2);
  });
});
