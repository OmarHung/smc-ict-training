// @vitest-environment happy-dom
import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test, vi } from "vitest";

import { DATASETS_ACTIVE_POLL_INTERVAL_MS } from "@/hooks/useDatasets";
import {
  BUILT_DETAIL,
  BUILT_VERSION,
  DATASET_PATHS,
  DATASET_STATISTICS,
  DATASET_VERSIONS,
  datasetPath,
  datasetRetryPath,
  FAILED_DETAIL,
  FAILED_VERSION,
  metaResponse,
  PENDING_VERSION,
  RETRIED_VERSION,
  SAMPLES,
  SAMPLES_META,
  samplesPath,
  SETUP_DEFINITIONS,
  statisticsPath,
} from "@/test/datasetFixtures";
import { MARKET_PATHS, MARKET_SYMBOLS } from "@/test/marketFixtures";
import { renderWithProviders } from "@/test/renderWithProviders";
import {
  BACKEND_UNREACHABLE_RESPONSE,
  countRequests,
  stubBackend,
  successResponse,
  type StubResponse,
} from "@/test/stubBackend";
import type { DatasetVersion } from "@/types/dataset";

import { DatasetsDashboard } from "./DatasetsDashboard";

const READ_PATHS = [DATASET_PATHS.list, MARKET_PATHS.symbols, DATASET_PATHS.definitions] as const;

const ONLINE: Record<string, StubResponse> = {
  [DATASET_PATHS.list]: successResponse(DATASET_VERSIONS),
  [MARKET_PATHS.symbols]: successResponse(MARKET_SYMBOLS),
  [DATASET_PATHS.definitions]: successResponse(SETUP_DEFINITIONS),
};

/** 建好的版本的明細、統計與第一頁樣本。 */
const BUILT_ROUTES: Record<string, StubResponse> = {
  [datasetPath(BUILT_VERSION.id)]: successResponse(BUILT_DETAIL),
  [statisticsPath(BUILT_VERSION.id)]: successResponse(DATASET_STATISTICS),
  [samplesPath(BUILT_VERSION.id)]: metaResponse(SAMPLES, SAMPLES_META),
};

const SUMMARY = "最近 2 個版本。";
const CHOOSE_HINT = "在版本清單按「檢視」，這裡會顯示那個版本的配方、品質檢查、統計與樣本。";

/** 等待中的版本建好之後的樣子：同一個 id，內容與建好的版本相同。 */
const NEWLY_BUILT: DatasetVersion = { ...BUILT_VERSION, id: PENDING_VERSION.id, version: 3 };

function region(name: string | RegExp): HTMLElement {
  return screen.getByRole("region", { name });
}

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("DatasetsDashboard", () => {
  test("says it is reading before the backend answers and shows no values", () => {
    stubBackend(ONLINE);

    renderWithProviders(<DatasetsDashboard />);

    expect(screen.getByText("正在讀取資料集…")).toBeTruthy();
    expect(screen.queryAllByRole("cell")).toHaveLength(0);
  });

  test("shows the versions, the build form and a hint to pick a version", async () => {
    stubBackend(ONLINE);

    renderWithProviders(<DatasetsDashboard />);

    expect(await screen.findByText(SUMMARY)).toBeTruthy();
    const versions = within(region("資料集版本 Versions"));
    expect(await versions.findByText("無法派送到背景工作佇列")).toBeTruthy();
    const form = within(region("建立資料集 New Dataset"));
    expect(await form.findByRole("checkbox", { name: "BTC-USDT-SWAP" })).toBeTruthy();
    expect(await form.findByRole("checkbox", { name: "sweep_mss_fvg_15m" })).toBeTruthy();
    expect(within(region("版本明細 Version")).getByText(CHOOSE_HINT)).toBeTruthy();
  });

  test("requests only the same-origin proxy paths, and nothing that writes", async () => {
    const fetchMock = stubBackend(ONLINE);

    renderWithProviders(<DatasetsDashboard />);
    await screen.findByText(SUMMARY);
    await within(region("建立資料集 New Dataset")).findByRole("checkbox", { name: "sweep_mss_fvg_15m" });

    expect(new Set(fetchMock.mock.calls.map(([path]) => path))).toEqual(new Set(READ_PATHS));
    expect(fetchMock.mock.calls.every(([, init]) => init?.method === "GET")).toBe(true);
  });

  test("shows an error in every panel, and no values, when the backend is offline", async () => {
    stubBackend(Object.fromEntries(READ_PATHS.map((path) => [path, BACKEND_UNREACHABLE_RESPONSE])));

    renderWithProviders(<DatasetsDashboard />);

    expect(await screen.findByText("目前無法取得資料集。")).toBeTruthy();
    expect(await screen.findByText("無法取得資料集版本")).toBeTruthy();
    expect(await screen.findByText(/無法載入標的清單/)).toBeTruthy();
    expect(await screen.findByText(/無法載入 Setup 定義/)).toBeTruthy();
    expect(screen.queryByRole("table")).toBeNull();
    expect(screen.queryByText(/USDT|\d{4}-\d{2}-\d{2}/)).toBeNull();
  });

  test("asks the backend for everything again when refresh is pressed", async () => {
    const user = userEvent.setup();
    const fetchMock = stubBackend(ONLINE);
    renderWithProviders(<DatasetsDashboard />);
    await screen.findByText(SUMMARY);
    await within(region("建立資料集 New Dataset")).findByRole("checkbox", { name: "sweep_mss_fvg_15m" });

    await user.click(screen.getByRole("button", { name: "重新整理" }));

    await waitFor(() => {
      for (const path of READ_PATHS) {
        expect(countRequests(fetchMock, path)).toBe(2);
      }
    });
  });

  test("reads a panel again when its own retry is pressed", async () => {
    const user = userEvent.setup();
    const routes: Record<string, StubResponse> = Object.fromEntries(
      READ_PATHS.map((path) => [path, BACKEND_UNREACHABLE_RESPONSE]),
    );
    stubBackend(routes);
    renderWithProviders(<DatasetsDashboard />);
    const versions = within(region("資料集版本 Versions"));
    const form = within(region("建立資料集 New Dataset"));
    await versions.findByText("無法取得資料集版本");
    await form.findByText(/無法載入標的清單/);
    await form.findByText(/無法載入 Setup 定義/);

    Object.assign(routes, ONLINE);
    await user.click(versions.getByRole("button", { name: "重試" }));
    const [retrySymbols, retryDefinitions] = form.getAllByRole("button", { name: "重試" });
    await user.click(retrySymbols);
    await user.click(retryDefinitions);

    expect(await versions.findByText("無法派送到背景工作佇列")).toBeTruthy();
    expect(await form.findByRole("checkbox", { name: "BTC-USDT-SWAP" })).toBeTruthy();
    expect(await form.findByRole("checkbox", { name: "sweep_mss_fvg_15m" })).toBeTruthy();
  });

  test("puts a newly requested version at the top of the list and starts updating by itself", async () => {
    const user = userEvent.setup();
    const routes: Record<string, StubResponse> = {
      ...ONLINE,
      [DATASET_PATHS.build]: successResponse(PENDING_VERSION, 202),
    };
    stubBackend(routes);
    renderWithProviders(<DatasetsDashboard />);
    const form = within(region("建立資料集 New Dataset"));
    await user.click(await form.findByRole("checkbox", { name: "BTC-USDT-SWAP" }));
    await user.click(await form.findByRole("checkbox", { name: "order_block_retest_1h" }));
    fireEvent.change(form.getByLabelText("名稱"), { target: { value: "btc-eth-2026" } });
    fireEvent.change(form.getByLabelText("開始時間 (UTC)"), { target: { value: "2026-06-01T00:00" } });
    fireEvent.change(form.getByLabelText("結束時間 (UTC)"), { target: { value: "2026-12-26T00:00" } });

    routes[DATASET_PATHS.list] = successResponse([PENDING_VERSION, ...DATASET_VERSIONS]);
    await user.click(form.getByRole("button", { name: "建立資料集" }));

    expect((await form.findByRole("status")).textContent).toContain("已建立 btc-eth-2026 v3");
    const versions = within(region("資料集版本 Versions"));
    expect(await versions.findByText("自動更新中")).toBeTruthy();
    expect(within(versions.getAllByRole("row")[1]).getByText("等待中")).toBeTruthy();
    expect(screen.getByText("最近 3 個版本，其中 1 個建置中。")).toBeTruthy();
  });

  test("runs a failed build again, then reads the list again and starts updating by itself", async () => {
    const user = userEvent.setup();
    const routes: Record<string, StubResponse> = {
      ...ONLINE,
      [datasetRetryPath(FAILED_VERSION.id)]: successResponse(RETRIED_VERSION, 202),
    };
    const fetchMock = stubBackend(routes);
    renderWithProviders(<DatasetsDashboard />);
    const versions = within(region("資料集版本 Versions"));
    const retryButton = await versions.findByRole("button", { name: "重新執行" });
    const listRequestsBefore = countRequests(fetchMock, DATASET_PATHS.list);

    routes[DATASET_PATHS.list] = successResponse([BUILT_VERSION, RETRIED_VERSION]);
    await user.click(retryButton);

    expect(await versions.findByText("自動更新中")).toBeTruthy();
    expect(versions.queryByText("無法派送到背景工作佇列")).toBeNull();
    await waitFor(() =>
      expect(countRequests(fetchMock, DATASET_PATHS.list)).toBeGreaterThan(listRequestsBefore),
    );
    expect(screen.getByText("最近 2 個版本，其中 1 個建置中。")).toBeTruthy();
  });
});

describe("DatasetsDashboard version detail", () => {
  test("shows the record, the statistics and the samples of the built version the user picks", async () => {
    const user = userEvent.setup();
    stubBackend({ ...ONLINE, ...BUILT_ROUTES });
    renderWithProviders(<DatasetsDashboard />);
    const versions = within(region("資料集版本 Versions"));

    await user.click((await versions.findAllByRole("button", { name: "檢視" }))[0]);

    const detail = within(await screen.findByRole("region", { name: "版本明細 btc-eth-2026 v2" }));
    expect(await detail.findByText("9f2c41d07ab35e68")).toBeTruthy();
    expect(await within(region("統計 Statistics")).findByText("整體")).toBeTruthy();
    expect(await within(region("樣本 Samples")).findByText("第 1–2 筆，共 2 筆")).toBeTruthy();
    expect(screen.queryByText(CHOOSE_HINT)).toBeNull();
    expect(versions.getByRole("button", { name: "檢視中" }).getAttribute("aria-pressed")).toBe("true");
  });

  test("keeps showing the version it had, and says it could not be updated, when a refresh fails", async () => {
    const user = userEvent.setup();
    const routes: Record<string, StubResponse> = { ...ONLINE, ...BUILT_ROUTES };
    stubBackend(routes);
    renderWithProviders(<DatasetsDashboard />);
    const versions = within(region("資料集版本 Versions"));
    await user.click((await versions.findAllByRole("button", { name: "檢視" }))[0]);
    const detail = within(await screen.findByRole("region", { name: "版本明細 btc-eth-2026 v2" }));
    await detail.findByText("9f2c41d07ab35e68");
    const samples = within(region("樣本 Samples"));
    await samples.findByText("第 1–2 筆，共 2 筆");

    for (const path of Object.keys(routes)) {
      routes[path] = BACKEND_UNREACHABLE_RESPONSE;
    }
    await user.click(screen.getByRole("button", { name: "重新整理" }));

    expect(await detail.findByText(/無法更新，顯示的是先前取得的資料/)).toBeTruthy();
    expect(await samples.findByText(/無法更新，顯示的是先前取得的資料/)).toBeTruthy();
    expect(detail.getByText("9f2c41d07ab35e68")).toBeTruthy();
    expect(samples.getByText("第 1–2 筆，共 2 筆")).toBeTruthy();
  });

  test("goes back to the hint when the picked version is no longer in the list", async () => {
    const user = userEvent.setup();
    const routes: Record<string, StubResponse> = { ...ONLINE, ...BUILT_ROUTES };
    stubBackend(routes);
    renderWithProviders(<DatasetsDashboard />);
    const versions = within(region("資料集版本 Versions"));
    await user.click((await versions.findAllByRole("button", { name: "檢視" }))[0]);
    await screen.findByRole("region", { name: "版本明細 btc-eth-2026 v2" });

    routes[DATASET_PATHS.list] = successResponse([FAILED_VERSION]);
    await user.click(screen.getByRole("button", { name: "重新整理" }));

    expect(await screen.findByText(CHOOSE_HINT)).toBeTruthy();
    expect(screen.queryByRole("region", { name: "版本明細 btc-eth-2026 v2" })).toBeNull();
    expect(versions.queryByRole("button", { name: "檢視中" })).toBeNull();
  });

  test("shows only the record of an unfinished version, without asking for statistics or samples", async () => {
    const user = userEvent.setup();
    const fetchMock = stubBackend({
      ...ONLINE,
      [datasetPath(FAILED_VERSION.id)]: successResponse(FAILED_DETAIL),
    });
    renderWithProviders(<DatasetsDashboard />);
    const versions = within(region("資料集版本 Versions"));

    await user.click((await versions.findAllByRole("button", { name: "檢視" }))[1]);

    const detail = within(await screen.findByRole("region", { name: "版本明細 btc-eth-2026 v1" }));
    expect(await detail.findByText(/沒有建好/)).toBeTruthy();
    expect(screen.queryByRole("region", { name: "統計 Statistics" })).toBeNull();
    expect(fetchMock.mock.calls.some(([path]) => /statistics|samples/.test(path))).toBe(false);
  });

  test("polls while a version is being built, then shows its statistics once it is ready", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    const routes: Record<string, StubResponse> = {
      ...ONLINE,
      [DATASET_PATHS.list]: successResponse([PENDING_VERSION]),
      [datasetPath(PENDING_VERSION.id)]: successResponse({ ...FAILED_DETAIL, ...PENDING_VERSION }),
      [statisticsPath(PENDING_VERSION.id)]: successResponse(DATASET_STATISTICS),
      [samplesPath(PENDING_VERSION.id)]: metaResponse(SAMPLES, SAMPLES_META),
    };
    const fetchMock = stubBackend(routes);
    renderWithProviders(<DatasetsDashboard />);
    const versions = within(region("資料集版本 Versions"));
    expect(await versions.findByText("自動更新中")).toBeTruthy();
    await user.click(versions.getByRole("button", { name: "檢視" }));
    expect(await screen.findByText(/還在等待建置/)).toBeTruthy();
    expect(countRequests(fetchMock, statisticsPath(PENDING_VERSION.id))).toBe(0);

    routes[DATASET_PATHS.list] = successResponse([NEWLY_BUILT]);
    routes[datasetPath(PENDING_VERSION.id)] = successResponse({ ...BUILT_DETAIL, ...NEWLY_BUILT });
    await act(() => vi.advanceTimersByTimeAsync(DATASETS_ACTIVE_POLL_INTERVAL_MS));

    expect(await versions.findByText(/最近/)).toBeTruthy();
    expect(versions.queryByText("自動更新中")).toBeNull();
    expect(await within(await screen.findByRole("region", { name: "統計 Statistics" })).findByText("整體")).toBeTruthy();
    expect(screen.queryByText(/還在等待建置/)).toBeNull();

    const pollsWhenSettled = countRequests(fetchMock, DATASET_PATHS.list);
    await act(() => vi.advanceTimersByTimeAsync(DATASETS_ACTIVE_POLL_INTERVAL_MS * 3));

    expect(countRequests(fetchMock, DATASET_PATHS.list)).toBe(pollsWhenSettled);
  });
});
