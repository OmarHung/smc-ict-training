// @vitest-environment happy-dom
import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { AGENT_PATHS, RAW_OBSERVATION } from "@/test/agentFixtures";
import { resetFakeEquityCharts } from "@/test/fakeEquityChart";
import { MARKET_PATHS, MARKET_SYMBOLS } from "@/test/marketFixtures";
import {
  ALREADY_RUNNING_RESPONSE,
  commandResponse,
  FAILED_ID,
  FAILED_SESSION,
  FIRST_PAGE,
  NEW_ID,
  NEW_SESSION,
  pageResponse,
  PAPER_PATHS,
  PAPER_SESSIONS,
  paperLedgerPath,
  paperSessionPath,
  RAW_EMPTY_PERFORMANCE,
  RAW_FAILED_DETAIL,
  RAW_NEW_DETAIL,
  RAW_PAPER_OPTIONS,
  RAW_RUNNING_DETAIL,
  RAW_STOPPED_DETAIL,
  RUNNING_ID,
  runningLedgerRoutes,
  STOPPED_ID,
  STOPPED_SESSION,
  STOPPING_SESSION,
} from "@/test/paperFixtures";
import { renderWithProviders } from "@/test/renderWithProviders";
import {
  BACKEND_UNREACHABLE_RESPONSE,
  countRequests,
  stubBackend,
  successResponse,
  type StubResponse,
} from "@/test/stubBackend";
import { MODELS, TRAINING_PATHS } from "@/test/trainingFixtures";

import { PaperTradingDashboard } from "./PaperTradingDashboard";

vi.mock("@/features/backtesting/equityChartInstance", () => import("@/test/fakeEquityChart"));
vi.mock("next/link", () => import("@/test/LinkStub"));
let searchParams: URLSearchParams;
vi.mock("next/navigation", () => ({ useSearchParams: () => searchParams }));

/** 排程每 60 秒處理一次（測試資料的設定），畫面每 30 秒更新一次。 */
const POLL_MS = 30_000;
const IDLE_MS = 60_000;
const ACTIVE_SUMMARY = "最近 3 個模擬交易帳戶，其中 1 個進行中。成交全部是模擬的。";
const EMPTY_PAGE = pageResponse([], { total: 0, limit: 25, offset: 0 });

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

/** 後端正常時這一頁會讀的每一條路徑。 */
function onlineRoutes(): Record<string, StubResponse> {
  return {
    [AGENT_PATHS.observations]: successResponse([]),
    [PAPER_PATHS.options]: successResponse(RAW_PAPER_OPTIONS),
    [PAPER_PATHS.sessions]: successResponse(PAPER_SESSIONS),
    [MARKET_PATHS.symbols]: successResponse(MARKET_SYMBOLS),
    [TRAINING_PATHS.models]: successResponse(MODELS),
    [paperSessionPath(RUNNING_ID)]: successResponse(RAW_RUNNING_DETAIL),
    [paperSessionPath(STOPPED_ID)]: successResponse(RAW_STOPPED_DETAIL),
    [paperSessionPath(FAILED_ID)]: successResponse(RAW_FAILED_DETAIL),
    [paperSessionPath(NEW_ID)]: successResponse(RAW_NEW_DETAIL),
    ...runningLedgerRoutes(RUNNING_ID),
    ...runningLedgerRoutes(STOPPED_ID),
    ...runningLedgerRoutes(FAILED_ID),
    ...emptyLedgerRoutes(NEW_ID),
  };
}

function open(overrides: Record<string, StubResponse> = {}, account?: string) {
  searchParams = new URLSearchParams(account ? { account } : undefined);
  const routes = { ...onlineRoutes(), ...overrides };
  const fetchMock = stubBackend(routes);
  renderWithProviders(<PaperTradingDashboard />);
  return { routes, fetchMock };
}

function accountsPanel() {
  return within(screen.getByRole("region", { name: "模擬交易帳戶 Accounts" }));
}

function formPanel() {
  return within(screen.getByRole("region", { name: "開始模擬交易 Start Paper Trading" }));
}

function statusCard() {
  return within(screen.getByRole("region", { name: "帳戶狀態 Status" }));
}

/** 「帳戶狀態」卡片裡的名稱：目前在看哪一個帳戶。 */
function viewedName(): string | null | undefined {
  return statusCard().getByText("名稱").nextElementSibling?.textContent;
}

/** 等到選定帳戶的每一塊都拿到資料（表單也已經拿到選項）。 */
async function waitForAccount(name: string) {
  await waitFor(() => expect(viewedName()).toBe(name));
  await screen.findByRole("heading", { level: 2, name: "績效報告 Performance" });
  await waitFor(() => expect(screen.queryByText(/^正在讀取/)).toBeNull());
}

beforeEach(() => {
  resetFakeEquityCharts();
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("PaperTradingDashboard", () => {
  test("states that this is a simulation before anything has loaded", () => {
    open();

    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("模擬交易 Paper Trading");
    expect(screen.getByRole("note", { name: "模擬交易的聲明" }).textContent).toContain(
      "成交全部是模擬的，系統沒有實盤下單功能",
    );
    expect(screen.getByText("正在讀取模擬交易帳戶…")).toBeTruthy();
    expect(screen.queryByRole("region", { name: "帳戶狀態 Status" })).toBeNull();
  });

  test("shows the most recent account by default", async () => {
    const { fetchMock } = open();

    await waitForAccount("paper-silver-bullet");

    expect(screen.getByText(ACTIVE_SUMMARY)).toBeTruthy();
    expect(accountsPanel().getByRole("button", { pressed: true }).getAttribute("aria-label")).toBe(
      "檢視 paper-silver-bullet",
    );
    expect(countRequests(fetchMock, paperSessionPath(RUNNING_ID))).toBe(1);
    expect(countRequests(fetchMock, paperSessionPath(STOPPED_ID))).toBe(0);
  });

  test("opens the account specified by the observation link instead of the most recent one", async () => {
    open({}, STOPPED_ID);

    await waitForAccount("paper-stopped");
    expect(accountsPanel().getByRole("button", { pressed: true }).getAttribute("aria-label")).toBe(
      "檢視 paper-stopped",
    );
  });

  test("links to the running account's observation", async () => {
    open({ [AGENT_PATHS.observations]: successResponse([RAW_OBSERVATION]) });

    const link = await screen.findByRole("link", { name: "查看這個帳戶的 AI 旁觀" });
    expect(link.getAttribute("href")).toBe(`/agents/observations/${RAW_OBSERVATION.id}`);
  });

  test("opens the setup form with the running account selected when no observation exists", async () => {
    open();

    const link = await screen.findByRole("link", { name: "設定這個帳戶的 AI 旁觀" });
    expect(link.getAttribute("href")).toBe(`/agents/observations?account=${RUNNING_ID}#start-observation`);
  });

  test("switches to the account the user picks", async () => {
    const user = userEvent.setup();
    const { fetchMock } = open();
    await waitForAccount("paper-silver-bullet");

    await user.click(accountsPanel().getByRole("button", { name: "檢視 paper-stopped" }));
    await waitForAccount("paper-stopped");

    expect(screen.getByText("已停止（使用者停止）：帳戶的內容不會再改變。")).toBeTruthy();
    expect(accountsPanel().getByRole("button", { pressed: true }).getAttribute("aria-label")).toBe(
      "檢視 paper-stopped",
    );
    expect(countRequests(fetchMock, paperLedgerPath("positions", STOPPED_ID))).toBe(1);
  });

  test("starts the other account from its first page with nothing expanded", async () => {
    const user = userEvent.setup();
    open();
    await waitForAccount("paper-silver-bullet");
    const trades = within(screen.getByRole("group", { name: "已出場的交易" }));
    await user.click(trades.getByRole("button", { name: "展開第 1 筆交易" }));
    expect(screen.getByRole("heading", { name: "成本拆解 Costs" })).toBeTruthy();

    await user.click(accountsPanel().getByRole("button", { name: "檢視 paper-failed" }));
    await waitForAccount("paper-failed");

    expect(screen.queryByRole("heading", { name: "成本拆解 Costs" })).toBeNull();
    expect(screen.getByLabelText<HTMLSelectElement>("決定").value).toBe("");
  });

  test("says there are no accounts and shows only the form when the list is empty", async () => {
    open({ [PAPER_PATHS.sessions]: successResponse([]) });

    expect(
      await screen.findByText("還沒有任何模擬交易帳戶。成交全部是模擬的，系統沒有實盤下單功能。"),
    ).toBeTruthy();
    expect(screen.queryByRole("region", { name: "帳戶狀態 Status" })).toBeNull();
    expect(await screen.findByRole("button", { name: "開始模擬交易" })).toBeTruthy();
  });

  test("says the accounts cannot be loaded and still offers the form", async () => {
    open({ [PAPER_PATHS.sessions]: BACKEND_UNREACHABLE_RESPONSE });

    expect(await screen.findByText("目前無法取得模擬交易帳戶。")).toBeTruthy();
    expect(accountsPanel().getByText("無法取得模擬交易帳戶")).toBeTruthy();
    expect(screen.queryByRole("region", { name: "帳戶狀態 Status" })).toBeNull();
    expect(await screen.findByRole("button", { name: "開始模擬交易" })).toBeTruthy();
  });

  test("loads the accounts when retried after a failure", async () => {
    const user = userEvent.setup();
    const { routes } = open({ [PAPER_PATHS.sessions]: BACKEND_UNREACHABLE_RESPONSE });
    await screen.findByText("目前無法取得模擬交易帳戶。");

    routes[PAPER_PATHS.sessions] = successResponse(PAPER_SESSIONS);
    await user.click(accountsPanel().getByRole("button", { name: "重試" }));

    expect(await screen.findByText(ACTIVE_SUMMARY)).toBeTruthy();
  });

  test("says the options cannot be loaded, retries them, and keeps showing the accounts", async () => {
    const user = userEvent.setup();
    const { routes } = open({ [PAPER_PATHS.options]: BACKEND_UNREACHABLE_RESPONSE });
    expect(await screen.findByText("無法取得模擬交易的選項")).toBeTruthy();
    await waitForAccount("paper-silver-bullet");

    routes[PAPER_PATHS.options] = successResponse(RAW_PAPER_OPTIONS);
    await user.click(formPanel().getByRole("button", { name: "重試" }));

    expect(await screen.findByRole("button", { name: "開始模擬交易" })).toBeTruthy();
  });

  test("retries the symbols and the models from the form", async () => {
    const user = userEvent.setup();
    const { routes, fetchMock } = open({
      [MARKET_PATHS.symbols]: BACKEND_UNREACHABLE_RESPONSE,
      [TRAINING_PATHS.models]: BACKEND_UNREACHABLE_RESPONSE,
    });
    await screen.findByText(/無法載入標的清單/);
    await screen.findByText(/無法載入模型清單/);

    routes[MARKET_PATHS.symbols] = successResponse(MARKET_SYMBOLS);
    routes[TRAINING_PATHS.models] = successResponse(MODELS);
    for (const retry of formPanel().getAllByRole("button", { name: "重試" })) {
      await user.click(retry);
    }

    expect(await screen.findByRole("checkbox", { name: "BTC-USDT-SWAP" })).toBeTruthy();
    await waitFor(() => expect(screen.queryByText(/無法載入模型清單/)).toBeNull());
    expect(countRequests(fetchMock, MARKET_PATHS.symbols)).toBe(2);
    expect(countRequests(fetchMock, TRAINING_PATHS.models)).toBe(2);
  });

  test("points it out when the backend reports that live trading is enabled", async () => {
    open({
      [PAPER_PATHS.options]: successResponse({ ...RAW_PAPER_OPTIONS, live_trading_enabled: true }),
    });

    expect((await screen.findByRole("alert")).textContent).toContain("live_trading_enabled");
  });

  test("reads everything again when refreshed", async () => {
    const user = userEvent.setup();
    const { fetchMock } = open();
    await waitForAccount("paper-silver-bullet");

    await user.click(screen.getByRole("button", { name: "重新整理" }));

    const paths = [
      PAPER_PATHS.options,
      PAPER_PATHS.sessions,
      MARKET_PATHS.symbols,
      TRAINING_PATHS.models,
      paperSessionPath(RUNNING_ID),
      ...Object.keys(runningLedgerRoutes(RUNNING_ID)),
    ];
    await waitFor(() =>
      expect(paths.map((path) => countRequests(fetchMock, path))).toEqual(paths.map(() => 2)),
    );
  });

  test("keeps the list and the account up to date while an account is in progress", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const { fetchMock } = open();
    await waitForAccount("paper-silver-bullet");
    expect(accountsPanel().getByText("自動更新中")).toBeTruthy();

    await act(() => vi.advanceTimersByTimeAsync(POLL_MS));

    await waitFor(() => expect(countRequests(fetchMock, PAPER_PATHS.sessions)).toBe(2));
    expect(countRequests(fetchMock, paperSessionPath(RUNNING_ID))).toBe(2);
    expect(countRequests(fetchMock, paperLedgerPath("positions", RUNNING_ID))).toBe(2);
  });

  test("polls at half the scheduler's interval", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const { fetchMock } = open({
      [PAPER_PATHS.options]: successResponse({ ...RAW_PAPER_OPTIONS, tick_interval_seconds: 300 }),
    });
    await waitForAccount("paper-silver-bullet");
    const before = countRequests(fetchMock, paperSessionPath(RUNNING_ID));

    await act(() => vi.advanceTimersByTimeAsync(POLL_MS * 2));
    expect(countRequests(fetchMock, paperSessionPath(RUNNING_ID))).toBe(before);

    await act(() => vi.advanceTimersByTimeAsync(150_000));
    await waitFor(() =>
      expect(countRequests(fetchMock, paperSessionPath(RUNNING_ID))).toBe(before + 1),
    );
  });

  test("never polls more often than every ten seconds, however fast the scheduler is", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const { fetchMock } = open({
      [PAPER_PATHS.options]: successResponse({ ...RAW_PAPER_OPTIONS, tick_interval_seconds: 2 }),
    });
    await waitForAccount("paper-silver-bullet");
    const before = countRequests(fetchMock, paperLedgerPath("positions", RUNNING_ID));

    await act(() => vi.advanceTimersByTimeAsync(9_000));
    expect(countRequests(fetchMock, paperLedgerPath("positions", RUNNING_ID))).toBe(before);

    await act(() => vi.advanceTimersByTimeAsync(2_000));
    await waitFor(() =>
      expect(countRequests(fetchMock, paperLedgerPath("positions", RUNNING_ID))).toBe(before + 1),
    );
  });

  test("does not poll the account, and only checks the list once a minute, when nothing is in progress", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const { fetchMock } = open({
      [PAPER_PATHS.sessions]: successResponse([STOPPED_SESSION, FAILED_SESSION]),
    });
    await waitForAccount("paper-stopped");
    expect(screen.getByText("最近 2 個模擬交易帳戶，沒有進行中的。成交全部是模擬的。")).toBeTruthy();
    expect(accountsPanel().queryByText("自動更新中")).toBeNull();

    await act(() => vi.advanceTimersByTimeAsync(POLL_MS));
    expect(countRequests(fetchMock, PAPER_PATHS.sessions)).toBe(1);

    await act(() => vi.advanceTimersByTimeAsync(IDLE_MS));
    await waitFor(() => expect(countRequests(fetchMock, PAPER_PATHS.sessions)).toBe(2));
    expect(countRequests(fetchMock, paperSessionPath(STOPPED_ID))).toBe(1);
    expect(countRequests(fetchMock, paperLedgerPath("positions", STOPPED_ID))).toBe(1);
  });

  test("stops saying it updates on its own when the list can no longer be refreshed", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const { routes } = open();
    await waitForAccount("paper-silver-bullet");

    routes[PAPER_PATHS.sessions] = BACKEND_UNREACHABLE_RESPONSE;
    await act(() => vi.advanceTimersByTimeAsync(POLL_MS));

    expect(await accountsPanel().findByText(/無法更新，顯示的是先前取得的資料/)).toBeTruthy();
    expect(accountsPanel().queryByText("自動更新中")).toBeNull();
    expect(viewedName()).toBe("paper-silver-bullet");
  });

  test("starts an account from the form and switches to it", async () => {
    const user = userEvent.setup();
    const { routes, fetchMock } = open({
      [PAPER_PATHS.start]: commandResponse(NEW_SESSION, 201),
    });
    await waitForAccount("paper-silver-bullet");
    await screen.findByRole("checkbox", { name: "BTC-USDT-SWAP" });
    const form = formPanel();
    fireEvent.change(form.getByLabelText("模擬交易名稱"), { target: { value: "paper-new" } });
    await user.click(form.getByRole("checkbox", { name: "order_block_retest_1h（1H）" }));
    await user.click(form.getByRole("checkbox", { name: "BTC-USDT-SWAP" }));

    routes[PAPER_PATHS.sessions] = successResponse([NEW_SESSION, ...PAPER_SESSIONS]);
    await user.click(form.getByRole("button", { name: "開始模擬交易" }));
    await waitForAccount("paper-new");

    expect(form.getByRole("status").textContent).toContain("已開始模擬交易 paper-new");
    expect(accountsPanel().getByRole("button", { pressed: true }).getAttribute("aria-label")).toBe(
      "檢視 paper-new",
    );
    expect(
      screen.getByText(
        "還沒有資料：這個帳戶還沒處理過任何一根 K 線，第一根撮合 K 線收盤之後才會有餘額、權益與損益。",
      ),
    ).toBeTruthy();
    const [, init] = fetchMock.mock.calls.find(([path]) => path === PAPER_PATHS.start)!;
    expect(JSON.parse(String(init?.body))).toMatchObject({
      name: "paper-new",
      max_days: 30,
      spec: { symbols: ["BTC-USDT-SWAP"], definitions: ["order_block_retest_1h"] },
    });
    expect(JSON.parse(String(init?.body)).spec).not.toHaveProperty("start");
  });

  test("stays on the current account and shows the backend's error when the start is refused", async () => {
    const user = userEvent.setup();
    open({ [PAPER_PATHS.start]: ALREADY_RUNNING_RESPONSE });
    await waitForAccount("paper-silver-bullet");
    await screen.findByRole("checkbox", { name: "BTC-USDT-SWAP" });
    const form = formPanel();
    fireEvent.change(form.getByLabelText("模擬交易名稱"), { target: { value: "paper-new" } });
    await user.click(form.getByRole("checkbox", { name: "order_block_retest_1h（1H）" }));
    await user.click(form.getByRole("checkbox", { name: "BTC-USDT-SWAP" }));

    await user.click(form.getByRole("button", { name: "開始模擬交易" }));

    expect((await form.findByRole("alert")).textContent).toContain(
      "PAPER_SESSION_ALREADY_RUNNING · HTTP 409",
    );
    expect(viewedName()).toBe("paper-silver-bullet");
    expect(accountsPanel().queryByRole("button", { name: "檢視 paper-new" })).toBeNull();
  });

  test("stops the running account after confirmation and shows it as stopping", async () => {
    const user = userEvent.setup();
    const { routes, fetchMock } = open({
      [PAPER_PATHS.stop]: commandResponse(STOPPING_SESSION, 202),
    });
    await waitForAccount("paper-silver-bullet");

    await user.click(statusCard().getByRole("button", { name: "停止模擬交易" }));
    routes[PAPER_PATHS.sessions] = successResponse([STOPPING_SESSION, STOPPED_SESSION, FAILED_SESSION]);
    routes[paperSessionPath(RUNNING_ID)] = successResponse({
      ...RAW_RUNNING_DETAIL,
      ...STOPPING_SESSION,
    });
    await user.click(statusCard().getByRole("button", { name: "確定停止" }));

    expect(
      await statusCard().findByText(/^停止中：已經要求停止，下一次處理時會以最後一根的收盤價平倉/),
    ).toBeTruthy();
    expect(statusCard().queryByRole("button", { name: "停止模擬交易" })).toBeNull();
    await waitFor(() =>
      expect(
        accountsPanel()
          .getByRole("button", { name: "檢視 paper-silver-bullet" })
          .closest("tr")?.textContent,
      ).toContain("停止中"),
    );
    const [, init] = fetchMock.mock.calls.find(([path]) => path === PAPER_PATHS.stop)!;
    expect(JSON.parse(String(init?.body))).toEqual({ session_id: RUNNING_ID });
    expect(accountsPanel().getByText("自動更新中")).toBeTruthy();
  });
});
