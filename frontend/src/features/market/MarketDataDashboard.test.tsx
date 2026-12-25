// @vitest-environment happy-dom
import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test, vi } from "vitest";

import { COVERAGE_RECHECK_DELAY_MS, SYNC_JOBS_ACTIVE_POLL_INTERVAL_MS } from "@/hooks/useSyncJobs";
import {
  CAPABILITIES,
  COVERAGE,
  MARKET_PATHS,
  MARKET_SYMBOLS,
  QUALITY_REPORTS,
  RUNNING_JOB,
  SUCCEEDED_JOB,
  SYNC_JOBS,
} from "@/test/marketFixtures";
import { renderWithProviders } from "@/test/renderWithProviders";
import {
  BACKEND_UNREACHABLE_RESPONSE,
  countRequests,
  stubBackend,
  successResponse,
  type StubResponse,
} from "@/test/stubBackend";
import type { SyncJob } from "@/types/market";

import { MarketDataDashboard } from "./MarketDataDashboard";

const READ_PATHS = [
  MARKET_PATHS.coverage,
  MARKET_PATHS.qualityReports,
  MARKET_PATHS.syncJobs,
  MARKET_PATHS.symbols,
  MARKET_PATHS.capabilities,
] as const;

const ONLINE: Record<string, StubResponse> = {
  [MARKET_PATHS.coverage]: successResponse(COVERAGE),
  [MARKET_PATHS.qualityReports]: successResponse(QUALITY_REPORTS),
  [MARKET_PATHS.syncJobs]: successResponse(SYNC_JOBS),
  [MARKET_PATHS.symbols]: successResponse(MARKET_SYMBOLS),
  [MARKET_PATHS.capabilities]: successResponse(CAPABILITIES),
};

const OFFLINE: Record<string, StubResponse> = Object.fromEntries(
  READ_PATHS.map((path) => [path, BACKEND_UNREACHABLE_RESPONSE]),
);

const SUMMARY = "2 個標的、4 組時間框架，共 87,827 根 K 線。";
const FINISHED_JOB: SyncJob = { ...RUNNING_JOB, status: "succeeded" };

function region(name: string): HTMLElement {
  return screen.getByRole("region", { name });
}

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("MarketDataDashboard", () => {
  test("says it is reading before the backend answers and shows no numbers", () => {
    stubBackend(ONLINE);

    renderWithProviders(<MarketDataDashboard />);

    expect(screen.getByText("正在讀取已收集的資料範圍…")).toBeTruthy();
    expect(screen.queryAllByRole("cell")).toHaveLength(0);
    expect(region("覆蓋範圍 Coverage").getAttribute("aria-busy")).toBe("true");
  });

  test("shows what the backend reports in every panel", async () => {
    stubBackend(ONLINE);

    renderWithProviders(<MarketDataDashboard />);

    expect(await screen.findByText(SUMMARY)).toBeTruthy();
    expect(within(region("覆蓋範圍 Coverage")).getAllByRole("row")).toHaveLength(5);
    const jobs = within(region("同步工作 Sync Jobs"));
    expect(await jobs.findByText("無法派送到背景工作佇列")).toBeTruthy();
    const quality = within(region("資料品質 Quality"));
    expect(await quality.findAllByRole("button", { name: "展開" })).toHaveLength(2);
    const instruments = within(region("標的與合約規格 Instruments"));
    expect(await instruments.findAllByText("尚未同步")).toHaveLength(6);
    const capabilities = within(region("資料來源能力 Capabilities"));
    expect(await capabilities.findByText("原因：adapter 尚未實作")).toBeTruthy();
    const form = within(region("建立同步工作 New Sync"));
    expect(await form.findByRole("checkbox", { name: "BTC-USDT-SWAP" })).toBeTruthy();
  });

  test("requests only the same-origin proxy paths, and nothing that writes", async () => {
    const fetchMock = stubBackend(ONLINE);

    renderWithProviders(<MarketDataDashboard />);
    await screen.findByText(SUMMARY);
    await within(region("資料來源能力 Capabilities")).findByText("原因：adapter 尚未實作");

    expect(new Set(fetchMock.mock.calls.map(([path]) => path))).toEqual(new Set(READ_PATHS));
    expect(fetchMock.mock.calls.every(([, init]) => init?.method === "GET")).toBe(true);
  });

  test("shows an error in every panel, and no values, when the backend is offline", async () => {
    stubBackend(OFFLINE);

    renderWithProviders(<MarketDataDashboard />);

    expect(await screen.findByText("目前無法取得資料覆蓋範圍，無法確認已收集的資料。")).toBeTruthy();
    for (const title of [
      "無法取得資料覆蓋範圍",
      "無法取得同步工作",
      "無法取得資料品質報告",
      "無法取得標的與合約規格",
      "無法取得資料來源能力",
    ]) {
      expect(await screen.findByText(title)).toBeTruthy();
    }
    expect(screen.getAllByText("BACKEND_UNREACHABLE · HTTP 502")).toHaveLength(5);
    expect(screen.getByText(/無法載入標的清單/)).toBeTruthy();
    expect(screen.queryByRole("table")).toBeNull();
    expect(screen.queryByText(/USDT|okx|尚未同步|\d{4}-\d{2}-\d{2}/)).toBeNull();
  });

  test("keeps one panel's failure inside that panel", async () => {
    stubBackend({ ...ONLINE, [MARKET_PATHS.qualityReports]: BACKEND_UNREACHABLE_RESPONSE });

    renderWithProviders(<MarketDataDashboard />);

    expect(await screen.findByText("無法取得資料品質報告")).toBeTruthy();
    expect(await screen.findByText(SUMMARY)).toBeTruthy();
    expect(screen.getAllByText("BACKEND_UNREACHABLE · HTTP 502")).toHaveLength(1);
  });

  test("asks the backend for everything again when refresh is pressed", async () => {
    const user = userEvent.setup();
    const fetchMock = stubBackend(ONLINE);
    renderWithProviders(<MarketDataDashboard />);
    await screen.findByText(SUMMARY);
    await within(region("資料來源能力 Capabilities")).findByText("原因：adapter 尚未實作");

    await user.click(screen.getByRole("button", { name: "重新整理" }));

    await waitFor(() => {
      for (const path of READ_PATHS) {
        expect(countRequests(fetchMock, path)).toBe(2);
      }
    });
  });

  test("recovers when the backend comes back and retry is pressed", async () => {
    const user = userEvent.setup();
    const routes = { ...OFFLINE };
    stubBackend(routes);
    renderWithProviders(<MarketDataDashboard />);
    const coverage = region("覆蓋範圍 Coverage");
    await within(coverage).findByText("無法取得資料覆蓋範圍");

    routes[MARKET_PATHS.coverage] = successResponse(COVERAGE);
    await user.click(within(coverage).getByRole("button", { name: "重試" }));

    expect(await within(coverage).findAllByRole("row")).toHaveLength(5);
    expect(screen.getByText(SUMMARY)).toBeTruthy();
  });

  test.each([
    ["同步工作 Sync Jobs", MARKET_PATHS.syncJobs],
    ["資料品質 Quality", MARKET_PATHS.qualityReports],
    ["標的與合約規格 Instruments", MARKET_PATHS.symbols],
    ["資料來源能力 Capabilities", MARKET_PATHS.capabilities],
    ["建立同步工作 New Sync", MARKET_PATHS.symbols],
  ])("asks only for that panel's data when retry is pressed in %s", async (name, path) => {
    const user = userEvent.setup();
    const fetchMock = stubBackend(OFFLINE);
    renderWithProviders(<MarketDataDashboard />);
    await waitFor(() => expect(screen.getAllByRole("button", { name: "重試" })).toHaveLength(6));
    const requestsBefore = fetchMock.mock.calls.length;

    await user.click(within(region(name)).getByRole("button", { name: "重試" }));

    await waitFor(() => expect(countRequests(fetchMock, path)).toBe(2));
    expect(fetchMock.mock.calls.length).toBe(requestsBefore + 1);
  });

  test("puts a newly created job at the top of the list and starts updating by itself", async () => {
    const user = userEvent.setup();
    const routes: Record<string, StubResponse> = {
      ...ONLINE,
      [MARKET_PATHS.sync]: successResponse([RUNNING_JOB], 202),
    };
    stubBackend(routes);
    renderWithProviders(<MarketDataDashboard />);
    const form = region("建立同步工作 New Sync");
    await user.click(await within(form).findByRole("checkbox", { name: "BTC-USDT-SWAP" }));
    await user.click(within(form).getByRole("checkbox", { name: "1H" }));

    routes[MARKET_PATHS.syncJobs] = successResponse([RUNNING_JOB, ...SYNC_JOBS]);
    await user.click(within(form).getByRole("button", { name: "建立同步工作" }));

    expect((await within(form).findByRole("status")).textContent).toBe(
      "已建立 1 個同步工作，進度會顯示在同步工作清單。",
    );
    const jobs = region("同步工作 Sync Jobs");
    expect(await within(jobs).findByText("自動更新中")).toBeTruthy();
    expect(within(within(jobs).getAllByRole("row")[1]).getByText("執行中")).toBeTruthy();
  });

  test("polls every two seconds while a job runs, then refreshes what the sync wrote and slows down", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const routes: Record<string, StubResponse> = {
      ...ONLINE,
      [MARKET_PATHS.syncJobs]: successResponse([RUNNING_JOB]),
    };
    const fetchMock = stubBackend(routes);
    renderWithProviders(<MarketDataDashboard />);
    const jobs = region("同步工作 Sync Jobs");
    expect(await within(jobs).findByText("自動更新中")).toBeTruthy();
    await screen.findByText(SUMMARY);

    routes[MARKET_PATHS.syncJobs] = successResponse([FINISHED_JOB, SUCCEEDED_JOB]);
    await act(() => vi.advanceTimersByTimeAsync(SYNC_JOBS_ACTIVE_POLL_INTERVAL_MS));

    expect(await within(jobs).findByText(/最近/)).toBeTruthy();
    expect(within(jobs).queryByText("自動更新中")).toBeNull();
    await waitFor(() => expect(countRequests(fetchMock, MARKET_PATHS.coverage)).toBe(2));
    expect(countRequests(fetchMock, MARKET_PATHS.qualityReports)).toBe(2);

    const pollsWhenSettled = countRequests(fetchMock, MARKET_PATHS.syncJobs);
    await act(() => vi.advanceTimersByTimeAsync(COVERAGE_RECHECK_DELAY_MS));

    // 全部結束之後不再每 2 秒輪詢；覆蓋範圍在後端快取過期之後再取一次。
    expect(countRequests(fetchMock, MARKET_PATHS.syncJobs)).toBe(pollsWhenSettled);
    await waitFor(() => expect(countRequests(fetchMock, MARKET_PATHS.coverage)).toBe(3));
  });
});
