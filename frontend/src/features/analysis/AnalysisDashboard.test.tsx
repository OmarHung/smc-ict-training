// @vitest-environment happy-dom
import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test, vi } from "vitest";

import { ANALYSIS_RUNS_ACTIVE_POLL_INTERVAL_MS } from "@/hooks/useAnalysisRuns";
import {
  ANALYSIS_PATHS,
  ANALYSIS_RUNS,
  FAILED_RUN,
  GAPPY_RUN,
  PENDING_RUN,
  RETRIED_RUN,
  retryPath,
  SNAPSHOT,
  SUCCEEDED_RUN,
} from "@/test/analysisFixtures";
import { MARKET_PATHS, MARKET_SYMBOLS } from "@/test/marketFixtures";
import { renderWithProviders } from "@/test/renderWithProviders";
import {
  BACKEND_UNREACHABLE_RESPONSE,
  countRequests,
  stubBackend,
  successResponse,
  type StubResponse,
} from "@/test/stubBackend";
import type { AnalysisRun } from "@/types/analysis";

import { AnalysisDashboard } from "./AnalysisDashboard";

const READ_PATHS = [ANALYSIS_PATHS.runs, ANALYSIS_PATHS.snapshot, MARKET_PATHS.symbols] as const;

const ONLINE: Record<string, StubResponse> = {
  [ANALYSIS_PATHS.runs]: successResponse(ANALYSIS_RUNS),
  [ANALYSIS_PATHS.snapshot]: successResponse(SNAPSHOT),
  [MARKET_PATHS.symbols]: successResponse(MARKET_SYMBOLS),
};

const SUMMARY = "最近 3 次分析。";
const FINISHED_RUN: AnalysisRun = { ...SUCCEEDED_RUN, id: PENDING_RUN.id, timeframe: "4H" };

function region(name: string): HTMLElement {
  return screen.getByRole("region", { name });
}

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("AnalysisDashboard", () => {
  test("says it is reading before the backend answers and shows no values", () => {
    stubBackend(ONLINE);

    renderWithProviders(<AnalysisDashboard />);

    expect(screen.getByText("正在讀取分析紀錄…")).toBeTruthy();
    expect(screen.queryAllByRole("cell")).toHaveLength(0);
  });

  test("shows the snapshot, the form and the runs the backend reports", async () => {
    stubBackend(ONLINE);

    renderWithProviders(<AnalysisDashboard />);

    expect(await screen.findByText(SUMMARY)).toBeTruthy();
    const runs = within(region("分析紀錄 Runs"));
    expect(await runs.findByText("無法派送到背景工作佇列")).toBeTruthy();
    const snapshot = within(region("多時間框架快照 Snapshot"));
    expect(await snapshot.findByText("以 1D 為準")).toBeTruthy();
    const form = within(region("建立分析 New Analysis"));
    expect(await form.findByRole("radio", { name: "BTC-USDT-SWAP" })).toBeTruthy();
  });

  test("requests only the same-origin proxy paths, and nothing that writes", async () => {
    const fetchMock = stubBackend(ONLINE);

    renderWithProviders(<AnalysisDashboard />);
    await screen.findByText(SUMMARY);
    await within(region("多時間框架快照 Snapshot")).findByText("以 1D 為準");

    expect(new Set(fetchMock.mock.calls.map(([path]) => path))).toEqual(new Set(READ_PATHS));
    expect(fetchMock.mock.calls.every(([, init]) => init?.method === "GET")).toBe(true);
  });

  test("shows an error in every panel, and no values, when the backend is offline", async () => {
    stubBackend(Object.fromEntries(READ_PATHS.map((path) => [path, BACKEND_UNREACHABLE_RESPONSE])));

    renderWithProviders(<AnalysisDashboard />);

    expect(await screen.findByText("目前無法取得分析紀錄。")).toBeTruthy();
    expect(await screen.findByText("無法取得分析紀錄")).toBeTruthy();
    expect(await screen.findByText("無法取得標的清單")).toBeTruthy();
    expect(screen.queryByRole("table")).toBeNull();
    expect(screen.queryByText(/USDT|Bullish|Bearish|\d{4}-\d{2}-\d{2}/)).toBeNull();
  });

  test("asks the backend for everything again when refresh is pressed", async () => {
    const user = userEvent.setup();
    const fetchMock = stubBackend(ONLINE);
    renderWithProviders(<AnalysisDashboard />);
    await screen.findByText(SUMMARY);
    await within(region("多時間框架快照 Snapshot")).findByText("以 1D 為準");

    await user.click(screen.getByRole("button", { name: "重新整理" }));

    await waitFor(() => {
      for (const path of READ_PATHS) {
        expect(countRequests(fetchMock, path)).toBe(2);
      }
    });
  });

  test("puts a newly created run at the top of the list and starts updating by itself", async () => {
    const user = userEvent.setup();
    const routes: Record<string, StubResponse> = {
      ...ONLINE,
      [ANALYSIS_PATHS.run]: successResponse([PENDING_RUN], 202),
    };
    stubBackend(routes);
    renderWithProviders(<AnalysisDashboard />);
    const form = region("建立分析 New Analysis");
    await user.click(await within(form).findByRole("radio", { name: "BTC-USDT-SWAP" }));
    await user.click(within(form).getByRole("checkbox", { name: "4H" }));

    routes[ANALYSIS_PATHS.runs] = successResponse([PENDING_RUN, ...ANALYSIS_RUNS]);
    await user.click(within(form).getByRole("button", { name: "建立分析" }));

    expect((await within(form).findByRole("status")).textContent).toContain("已建立 1 個分析");
    const runs = region("分析紀錄 Runs");
    expect(await within(runs).findByText("自動更新中")).toBeTruthy();
    expect(within(within(runs).getAllByRole("row")[1]).getByText("等待中")).toBeTruthy();
    expect(screen.getByText("最近 4 次分析，其中 1 次進行中。")).toBeTruthy();
  });

  test("runs a failed analysis again, then reads the list again and starts updating by itself", async () => {
    const user = userEvent.setup();
    const routes: Record<string, StubResponse> = {
      ...ONLINE,
      [retryPath(FAILED_RUN.id)]: successResponse(RETRIED_RUN, 202),
    };
    const fetchMock = stubBackend(routes);
    renderWithProviders(<AnalysisDashboard />);
    const runs = region("分析紀錄 Runs");
    const retryButton = await within(runs).findByRole("button", { name: "重新執行" });
    const listRequestsBefore = countRequests(fetchMock, ANALYSIS_PATHS.runs);

    routes[ANALYSIS_PATHS.runs] = successResponse([SUCCEEDED_RUN, RETRIED_RUN, GAPPY_RUN]);
    await user.click(retryButton);

    expect(await within(runs).findByText("自動更新中")).toBeTruthy();
    expect(within(runs).queryByRole("button", { name: "重新執行" })).toBeNull();
    expect(within(runs).queryByText("無法派送到背景工作佇列")).toBeNull();
    await waitFor(() =>
      expect(countRequests(fetchMock, ANALYSIS_PATHS.runs)).toBeGreaterThan(listRequestsBefore),
    );
    expect(screen.getByText("最近 3 次分析，其中 1 次進行中。")).toBeTruthy();
  });

  test("polls every two seconds while a run is in progress, then refreshes the snapshot and slows down", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const routes: Record<string, StubResponse> = {
      ...ONLINE,
      [ANALYSIS_PATHS.runs]: successResponse([PENDING_RUN]),
    };
    const fetchMock = stubBackend(routes);
    renderWithProviders(<AnalysisDashboard />);
    const runs = region("分析紀錄 Runs");
    expect(await within(runs).findByText("自動更新中")).toBeTruthy();
    await within(region("多時間框架快照 Snapshot")).findByText("以 1D 為準");

    routes[ANALYSIS_PATHS.runs] = successResponse([FINISHED_RUN]);
    await act(() => vi.advanceTimersByTimeAsync(ANALYSIS_RUNS_ACTIVE_POLL_INTERVAL_MS));

    expect(await within(runs).findByText(/最近/)).toBeTruthy();
    expect(within(runs).queryByText("自動更新中")).toBeNull();
    await waitFor(() => expect(countRequests(fetchMock, ANALYSIS_PATHS.snapshot)).toBe(2));

    const pollsWhenSettled = countRequests(fetchMock, ANALYSIS_PATHS.runs);
    await act(() => vi.advanceTimersByTimeAsync(ANALYSIS_RUNS_ACTIVE_POLL_INTERVAL_MS * 3));

    expect(countRequests(fetchMock, ANALYSIS_PATHS.runs)).toBe(pollsWhenSettled);
  });
});
