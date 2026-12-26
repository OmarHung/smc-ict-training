// @vitest-environment happy-dom
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { PAPER_QUERY_KEYS } from "@/hooks/usePaperTrading";
import { resetFakeEquityCharts } from "@/test/fakeEquityChart";
import {
  FAILED_ID,
  FAILED_MESSAGE,
  FIRST_PAGE,
  NEW_ID,
  pageResponse,
  PAPER_NOT_FOUND_RESPONSE,
  PAPER_PATHS,
  PAPER_SESSIONS,
  paperLedgerPath,
  paperSessionPath,
  RAW_EMPTY_PERFORMANCE,
  RAW_FAILED_DETAIL,
  RAW_NEW_DETAIL,
  RAW_RUNNING_DETAIL,
  RAW_STOPPED_DETAIL,
  RUNNING_ID,
  runningLedgerRoutes,
  STOPPED_ID,
} from "@/test/paperFixtures";
import { createQueryTestContext, renderWithProviders } from "@/test/renderWithProviders";
import {
  BACKEND_UNREACHABLE_RESPONSE,
  countRequests,
  stubBackend,
  successResponse,
  type StubResponse,
} from "@/test/stubBackend";

import { PaperAccount } from "./PaperAccount";

vi.mock("@/features/backtesting/equityChartInstance", () => import("@/test/fakeEquityChart"));

const POLL_MS = 30_000;
const SESSION_PATH = paperSessionPath(RUNNING_ID);
const POSITIONS_PATH = paperLedgerPath("positions");
const TRADES_PATH = paperLedgerPath("trades", RUNNING_ID, FIRST_PAGE);

const SECTIONS = [
  "帳戶狀態 Status",
  "帳戶總覽 Account",
  "使用中的策略與模型 Strategy & Model",
  "還持有的部位 Open Positions",
  "進場單 Orders",
  "已出場的交易 Closed Positions",
  "訊號 Signals",
  "交易明細 Transactions",
  "權益曲線與回撤 Equity & Drawdown",
  "績效報告 Performance",
];

const EMPTY_PAGE = pageResponse([], { total: 0, limit: 25, offset: 0 });

/** 還沒處理過任何一根 K 線的帳戶：底下什麼都還沒有。 */
function emptyLedgerRoutes(sessionId: string): Record<string, StubResponse> {
  return {
    [paperLedgerPath("positions", sessionId)]: successResponse([]),
    [paperLedgerPath("trades", sessionId, FIRST_PAGE)]: EMPTY_PAGE,
    [paperLedgerPath("signals", sessionId, FIRST_PAGE)]: EMPTY_PAGE,
    [paperLedgerPath("orders", sessionId, FIRST_PAGE)]: EMPTY_PAGE,
    [paperLedgerPath("transactions", sessionId, FIRST_PAGE)]: EMPTY_PAGE,
    [paperLedgerPath("equity", sessionId)]: successResponse([]),
    [paperLedgerPath("performance", sessionId)]: successResponse(RAW_EMPTY_PERFORMANCE),
  };
}

function renderAccount(sessionId: string, routes: Record<string, StubResponse>) {
  const fetchMock = stubBackend(routes);
  renderWithProviders(<PaperAccount pollIntervalMs={POLL_MS} sessionId={sessionId} />);
  return fetchMock;
}

function runningRoutes(): Record<string, StubResponse> {
  return {
    [SESSION_PATH]: successResponse(RAW_RUNNING_DETAIL),
    [PAPER_PATHS.sessions]: successResponse(PAPER_SESSIONS),
    ...runningLedgerRoutes(),
  };
}

/** 畫面上每一張卡片的標題，依順序。 */
function sections(): (string | null)[] {
  return screen.getAllByRole("heading", { level: 2 }).map((heading) => heading.textContent);
}

/** 等到每一塊都拿到資料。 */
async function waitUntilLoaded() {
  await screen.findByLabelText("總覽");
  await screen.findByRole("group", { name: "已出場的交易" });
  await screen.findByRole("group", { name: "訊號" });
  await screen.findByRole("group", { name: "交易明細" });
  await screen.findByRole("group", { name: "進場單" });
  await screen.findByRole("group", { name: "還持有的部位" });
}

beforeEach(() => {
  resetFakeEquityCharts();
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("PaperAccount", () => {
  test("says it is loading and asks for nothing else before the account arrives", () => {
    const fetchMock = renderAccount(RUNNING_ID, runningRoutes());

    expect(screen.getByRole("status").textContent).toBe("正在讀取這個模擬交易帳戶…");
    expect(sections()).toEqual(["帳戶狀態 Status"]);
    expect(fetchMock.mock.calls.map(([path]) => path)).toEqual([SESSION_PATH]);
  });

  test("shows every part of a running account", async () => {
    renderAccount(RUNNING_ID, runningRoutes());
    await waitUntilLoaded();

    expect(sections()).toEqual(SECTIONS);
    expect(screen.getByText("進行中：排程定期處理，新的 K 線收盤之後帳戶才會前進。")).toBeTruthy();
    expect(screen.getByRole("button", { name: "停止模擬交易" })).toBeTruthy();
  });

  test("names the equity chart after the account", async () => {
    renderAccount(RUNNING_ID, runningRoutes());

    expect(
      await screen.findByRole("group", { name: "paper-silver-bullet 的權益曲線與回撤" }),
    ).toBeTruthy();
  });

  test("shows the error and nothing below it when the account cannot be loaded", async () => {
    const fetchMock = renderAccount(RUNNING_ID, { [SESSION_PATH]: PAPER_NOT_FOUND_RESPONSE });

    expect(await screen.findByText("無法取得這個模擬交易帳戶")).toBeTruthy();
    expect(screen.getByText("NOT_FOUND · HTTP 404")).toBeTruthy();
    expect(sections()).toEqual(["帳戶狀態 Status"]);
    expect(countRequests(fetchMock, POSITIONS_PATH)).toBe(0);
  });

  test("loads the account when retried after a failure", async () => {
    const user = userEvent.setup();
    const routes: Record<string, StubResponse> = {
      ...runningRoutes(),
      [SESSION_PATH]: BACKEND_UNREACHABLE_RESPONSE,
    };
    renderAccount(RUNNING_ID, routes);
    await screen.findByText("無法取得這個模擬交易帳戶");

    routes[SESSION_PATH] = successResponse(RAW_RUNNING_DETAIL);
    await user.click(screen.getByRole("button", { name: "重試" }));
    await waitUntilLoaded();

    expect(sections()).toEqual(SECTIONS);
  });

  test("says there is no data yet in every part of an account that has not processed anything", async () => {
    renderAccount(NEW_ID, {
      [paperSessionPath(NEW_ID)]: successResponse(RAW_NEW_DETAIL),
      ...emptyLedgerRoutes(NEW_ID),
    });

    expect(await screen.findByText("這個帳戶還沒有任何訊號。")).toBeTruthy();
    expect(await screen.findByText("目前沒有持有任何部位。")).toBeTruthy();
    const noData = (await screen.findAllByText(/^還沒有資料：/)).map((note) => note.textContent);
    expect(noData).toEqual([
      "還沒有資料：這個帳戶還沒處理過任何一根 K 線，第一根撮合 K 線收盤之後才會有餘額、權益與損益。",
      "還沒有資料：後端回傳的資料點不到 2 個，沒有足夠的資料點可以畫出權益曲線。",
      "還沒有資料：這個帳戶還沒處理過任何一根 K 線，沒有績效報告。交易累積到 30 筆以上，統計量才有參考價值。",
    ]);
  });

  test("shows why a failed account stopped and still shows what was recorded", async () => {
    renderAccount(FAILED_ID, {
      [paperSessionPath(FAILED_ID)]: successResponse(RAW_FAILED_DETAIL),
      ...runningLedgerRoutes(FAILED_ID),
    });

    expect((await screen.findByRole("alert")).textContent).toContain(FAILED_MESSAGE);
    expect(await screen.findByRole("group", { name: "已出場的交易" })).toBeTruthy();
    expect(sections()).toEqual(SECTIONS);
    expect(screen.queryByRole("button", { name: "停止模擬交易" })).toBeNull();
  });

  test("keeps every part of a running account up to date", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const fetchMock = renderAccount(RUNNING_ID, runningRoutes());
    await waitUntilLoaded();
    expect(countRequests(fetchMock, SESSION_PATH)).toBe(1);

    await act(() => vi.advanceTimersByTimeAsync(POLL_MS));

    await waitFor(() => expect(countRequests(fetchMock, SESSION_PATH)).toBe(2));
    for (const path of Object.keys(runningLedgerRoutes())) {
      expect(countRequests(fetchMock, path)).toBe(2);
    }
  });

  test("does not poll an account that has ended", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const routes = {
      [paperSessionPath(STOPPED_ID)]: successResponse(RAW_STOPPED_DETAIL),
      ...runningLedgerRoutes(STOPPED_ID),
    };
    const fetchMock = renderAccount(STOPPED_ID, routes);
    await waitUntilLoaded();

    await act(() => vi.advanceTimersByTimeAsync(POLL_MS * 3));

    for (const path of Object.keys(routes)) {
      expect(countRequests(fetchMock, path)).toBe(1);
    }
  });

  test("reads everything once more at the moment the account ends", async () => {
    const routes = runningRoutes();
    const fetchMock = stubBackend(routes);
    const { queryClient, wrapper } = createQueryTestContext();
    queryClient.setQueryData(PAPER_QUERY_KEYS.sessions, PAPER_SESSIONS);
    render(<PaperAccount pollIntervalMs={POLL_MS} sessionId={RUNNING_ID} />, { wrapper });
    await waitUntilLoaded();
    const ledgerPaths = Object.keys(runningLedgerRoutes());
    expect(ledgerPaths.map((path) => countRequests(fetchMock, path))).toEqual(
      ledgerPaths.map(() => 1),
    );

    // 沒有等到下一次輪詢：只讓帳戶本身重新取得一次，這一次它已經停止了。
    routes[SESSION_PATH] = successResponse({ ...RAW_STOPPED_DETAIL, id: RUNNING_ID });
    await act(() =>
      queryClient.invalidateQueries({ queryKey: PAPER_QUERY_KEYS.session(RUNNING_ID) }),
    );

    await screen.findByText("已停止（使用者停止）：帳戶的內容不會再改變。");
    await waitFor(() =>
      expect(ledgerPaths.map((path) => countRequests(fetchMock, path))).toEqual(
        ledgerPaths.map(() => 2),
      ),
    );
    expect(queryClient.getQueryState(PAPER_QUERY_KEYS.sessions)?.isInvalidated).toBe(true);
    expect(screen.queryByRole("button", { name: "停止模擬交易" })).toBeNull();
  });

  test("stops polling once the account has ended", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const routes = runningRoutes();
    const fetchMock = renderAccount(RUNNING_ID, routes);
    await waitUntilLoaded();

    routes[SESSION_PATH] = successResponse({ ...RAW_STOPPED_DETAIL, id: RUNNING_ID });
    await act(() => vi.advanceTimersByTimeAsync(POLL_MS));
    await screen.findByText("已停止（使用者停止）：帳戶的內容不會再改變。");
    await waitFor(() => expect(countRequests(fetchMock, TRADES_PATH)).toBeGreaterThanOrEqual(2));
    await act(() => vi.advanceTimersByTimeAsync(0));

    const paths = Object.keys(routes);
    const settled = paths.map((path) => countRequests(fetchMock, path));
    await act(() => vi.advanceTimersByTimeAsync(POLL_MS * 3));

    expect(paths.map((path) => countRequests(fetchMock, path))).toEqual(settled);
    expect(countRequests(fetchMock, SESSION_PATH)).toBe(2);
  });

  test("keeps the account on screen and says it was not updated when a refresh fails", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const routes = runningRoutes();
    renderAccount(RUNNING_ID, routes);
    await waitUntilLoaded();

    routes[SESSION_PATH] = BACKEND_UNREACHABLE_RESPONSE;
    await act(() => vi.advanceTimersByTimeAsync(POLL_MS));

    const status = screen.getByRole("region", { name: "帳戶狀態 Status" });
    expect((await within(status).findByText(/無法更新，顯示的是先前取得的資料/)).textContent).toBe(
      "無法更新，顯示的是先前取得的資料 (BACKEND_UNREACHABLE)",
    );
    expect(sections()).toEqual(SECTIONS);
  });
});
