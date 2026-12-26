// @vitest-environment happy-dom
import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test, vi } from "vitest";

import { BACKTEST_ACTIVE_POLL_INTERVAL_MS } from "@/hooks/useBacktests";
import type { ResourceView } from "@/lib/resourceView";
import {
  BACKTEST_PATHS,
  backtestRetryPath,
  FAILED_JOB,
  RAW_JOBS,
  RAW_OPTIONS,
  RETRIED_JOB,
  RULE_JOB,
  RUNNING_JOB,
} from "@/test/backtestFixtures";
import { MARKET_PATHS, MARKET_SYMBOLS } from "@/test/marketFixtures";
import { renderWithProviders } from "@/test/renderWithProviders";
import {
  BACKEND_UNREACHABLE_RESPONSE,
  countRequests,
  stubBackend,
  successResponse,
  type StubResponse,
} from "@/test/stubBackend";
import { MODELS, TRAINING_PATHS } from "@/test/trainingFixtures";
import type { BacktestJob, BacktestOptions } from "@/types/backtest";
import type { MarketSymbol } from "@/types/market";
import type { Model } from "@/types/training";

import { BacktestsDashboard } from "./BacktestsDashboard";

vi.mock("next/link", () => import("@/test/LinkStub"));

type FormStandInProps = {
  optionsView: ResourceView<BacktestOptions>;
  symbolsView: ResourceView<readonly MarketSymbol[]>;
  modelsView: ResourceView<readonly Model[]>;
  onRetryOptions: () => void;
  onRetrySymbols: () => void;
  onRetryModels: () => void;
  className?: string;
};

/** 一份資料目前的狀態：還在讀、取不到（錯誤代碼），或是有幾筆。 */
function describeView<T>(view: ResourceView<T>, count: (data: T) => number): string {
  if (view.kind === "ready") {
    return `${count(view.data)} 筆`;
  }
  return view.kind === "error" ? view.error.code : "讀取中";
}

// 表單由另一個元件負責；這裡只確認這一頁把資料與重試交給它。
vi.mock("./BacktestForm", () => ({
  BacktestForm: ({
    optionsView,
    symbolsView,
    modelsView,
    onRetryOptions,
    onRetrySymbols,
    onRetryModels,
    className,
  }: FormStandInProps) => (
    <section aria-label="建立回測表單" className={className}>
      <p>定義：{describeView(optionsView, (options) => options.definitions.length)}</p>
      <p>標的：{describeView(symbolsView, (symbols) => symbols.length)}</p>
      <p>模型：{describeView(modelsView, (models) => models.length)}</p>
      <button onClick={onRetryOptions} type="button">
        重讀選項
      </button>
      <button onClick={onRetrySymbols} type="button">
        重讀標的
      </button>
      <button onClick={onRetryModels} type="button">
        重讀模型
      </button>
    </section>
  ),
}));

const READ_PATHS = [
  BACKTEST_PATHS.backtests,
  BACKTEST_PATHS.options,
  MARKET_PATHS.symbols,
  TRAINING_PATHS.models,
] as const;

const ONLINE: Record<string, StubResponse> = {
  [BACKTEST_PATHS.backtests]: successResponse(RAW_JOBS),
  [BACKTEST_PATHS.options]: successResponse(RAW_OPTIONS),
  [MARKET_PATHS.symbols]: successResponse(MARKET_SYMBOLS),
  [TRAINING_PATHS.models]: successResponse(MODELS),
};

const OFFLINE: Record<string, StubResponse> = Object.fromEntries(
  READ_PATHS.map((path) => [path, BACKEND_UNREACHABLE_RESPONSE]),
);

const SUMMARY = "最近 3 個回測。";
const COSTS_NOTE = "以下績效皆已扣除交易成本（手續費、滑價與點差、資金費率）。";

/** 執行中的回測完成之後的樣子：同一個 id，帶著純規則策略的摘要。 */
const NEWLY_FINISHED: BacktestJob = {
  ...RUNNING_JOB,
  status: "succeeded",
  stage: null,
  results: RULE_JOB.results,
  finished_at: "2026-12-26T05:12:30.000000Z",
};

function jobsPanel() {
  return within(screen.getByRole("region", { name: "回測 Backtests" }));
}

function formPanel() {
  return within(screen.getByRole("region", { name: "建立回測表單" }));
}

async function renderOnline(routes: Record<string, StubResponse> = { ...ONLINE }) {
  const fetchMock = stubBackend(routes);
  renderWithProviders(<BacktestsDashboard />);
  await screen.findByText(SUMMARY);
  await formPanel().findByText("模型：2 筆");
  return fetchMock;
}

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("BacktestsDashboard", () => {
  test("says it is reading before the backend answers and shows no values", () => {
    stubBackend(ONLINE);

    renderWithProviders(<BacktestsDashboard />);

    expect(screen.getByRole("heading", { level: 1, name: "回測 Backtests" })).toBeTruthy();
    expect(screen.getByText("正在讀取回測…")).toBeTruthy();
    expect(screen.queryAllByRole("cell")).toHaveLength(0);
    expect(formPanel().getByText("定義：讀取中")).toBeTruthy();
  });

  test("lists the backtests with the summary of every strategy, costs deducted", async () => {
    await renderOnline();

    const panel = jobsPanel();
    expect(panel.getByText(/^最近/).textContent).toBe("最近 3 個回測");
    expect(
      ["ai-filter-2026-out-of-sample", "ai-filter-2026-apr-dec", "rule-2026-all-setups"].map(
        (name) => panel.getByRole("link", { name }).getAttribute("href"),
      ),
    ).toEqual([
      "/backtests/cda3dd74-af93-448a-be24-b314a8d8d792",
      "/backtests/ae9e256b-a882-419f-9d1f-10e29a13f183",
      "/backtests/4a29195b-10bb-4fb4-a106-939f2b25c50f",
    ]);
    expect(panel.getAllByText(COSTS_NOTE)).toHaveLength(3);
    expect(panel.getByText("含樣本內 135 / 183 筆：績效高估")).toBeTruthy();
    expect(panel.queryByText("自動更新中")).toBeNull();
  });

  test("hands the options, the symbols and the models from the backend to the form", async () => {
    await renderOnline();

    const form = formPanel();
    expect(form.getByText("定義：6 筆")).toBeTruthy();
    expect(form.getByText("標的：2 筆")).toBeTruthy();
    expect(form.getByText("模型：2 筆")).toBeTruthy();
  });

  test("shows an error in every panel, and no values, when the backend is offline", async () => {
    stubBackend(OFFLINE);

    renderWithProviders(<BacktestsDashboard />);

    expect(await screen.findByText("目前無法取得回測。")).toBeTruthy();
    expect(await jobsPanel().findByText("無法取得回測")).toBeTruthy();
    expect(await formPanel().findByText("定義：BACKEND_UNREACHABLE")).toBeTruthy();
    expect(await formPanel().findByText("標的：BACKEND_UNREACHABLE")).toBeTruthy();
    expect(await formPanel().findByText("模型：BACKEND_UNREACHABLE")).toBeTruthy();
    expect(screen.queryByRole("table")).toBeNull();
    expect(screen.queryByText(/rule-2026|\d{4}-\d{2}-\d{2}/)).toBeNull();
  });

  test("asks the backend for everything again when refresh is pressed", async () => {
    const user = userEvent.setup();
    const fetchMock = await renderOnline();

    await user.click(screen.getByRole("button", { name: "重新整理" }));

    await waitFor(() => {
      for (const path of READ_PATHS) {
        expect(countRequests(fetchMock, path)).toBe(2);
      }
    });
  });

  test("reads each part again when its own retry is pressed", async () => {
    const user = userEvent.setup();
    const routes = { ...OFFLINE };
    stubBackend(routes);
    renderWithProviders(<BacktestsDashboard />);
    await jobsPanel().findByText("無法取得回測");
    await formPanel().findByText("模型：BACKEND_UNREACHABLE");

    Object.assign(routes, ONLINE);
    await user.click(jobsPanel().getByRole("button", { name: "重試" }));
    await user.click(formPanel().getByRole("button", { name: "重讀選項" }));
    await user.click(formPanel().getByRole("button", { name: "重讀標的" }));
    await user.click(formPanel().getByRole("button", { name: "重讀模型" }));

    expect(await screen.findByText(SUMMARY)).toBeTruthy();
    expect(await formPanel().findByText("定義：6 筆")).toBeTruthy();
    expect(await formPanel().findByText("標的：2 筆")).toBeTruthy();
    expect(await formPanel().findByText("模型：2 筆")).toBeTruthy();
  });

  test("keeps showing the list and says it could not be updated when a refresh fails", async () => {
    const user = userEvent.setup();
    const routes = { ...ONLINE };
    await renderOnline(routes);

    routes[BACKTEST_PATHS.backtests] = BACKEND_UNREACHABLE_RESPONSE;
    await user.click(screen.getByRole("button", { name: "重新整理" }));

    expect(
      (await jobsPanel().findByText(/無法更新，顯示的是先前取得的資料/)).textContent,
    ).toContain("BACKEND_UNREACHABLE");
    expect(jobsPanel().getByRole("link", { name: "rule-2026-all-setups" })).toBeTruthy();
    expect(screen.getByText(SUMMARY)).toBeTruthy();
  });

  test("puts a failed backtest back in the queue and starts following it", async () => {
    const user = userEvent.setup();
    const routes: Record<string, StubResponse> = {
      ...ONLINE,
      [BACKTEST_PATHS.backtests]: successResponse([FAILED_JOB]),
      [backtestRetryPath(FAILED_JOB.id)]: successResponse(RETRIED_JOB, 202),
    };
    stubBackend(routes);
    renderWithProviders(<BacktestsDashboard />);
    await screen.findByText("最近 1 個回測。");

    routes[BACKTEST_PATHS.backtests] = successResponse([RETRIED_JOB]);
    await user.click(jobsPanel().getByRole("button", { name: "重新執行" }));

    expect(await jobsPanel().findByText("自動更新中")).toBeTruthy();
    expect(within(jobsPanel().getAllByRole("row")[1]).getByText("等待中")).toBeTruthy();
    expect(jobsPanel().queryByText(FAILED_JOB.error_message ?? "")).toBeNull();
    expect(screen.getByText("最近 1 個回測，其中 1 個進行中。")).toBeTruthy();
  });

  test("polls while a backtest is running and stops once it has finished", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const routes: Record<string, StubResponse> = {
      ...ONLINE,
      [BACKTEST_PATHS.backtests]: successResponse([RUNNING_JOB]),
    };
    const fetchMock = stubBackend(routes);
    renderWithProviders(<BacktestsDashboard />);
    expect(await jobsPanel().findByText("自動更新中")).toBeTruthy();
    expect(jobsPanel().getByText("階段：撮合交易 Simulating")).toBeTruthy();
    expect(jobsPanel().queryByRole("group", { name: /的策略摘要/ })).toBeNull();

    routes[BACKTEST_PATHS.backtests] = successResponse([NEWLY_FINISHED]);
    await act(() => vi.advanceTimersByTimeAsync(BACKTEST_ACTIVE_POLL_INTERVAL_MS));

    expect(
      await jobsPanel().findByRole("group", { name: `${RUNNING_JOB.name} 的策略摘要` }),
    ).toBeTruthy();
    expect(jobsPanel().queryByText("自動更新中")).toBeNull();
    expect(screen.getByText("最近 1 個回測。")).toBeTruthy();

    const pollsWhenSettled = countRequests(fetchMock, BACKTEST_PATHS.backtests);
    await act(() => vi.advanceTimersByTimeAsync(BACKTEST_ACTIVE_POLL_INTERVAL_MS * 3));

    expect(countRequests(fetchMock, BACKTEST_PATHS.backtests)).toBe(pollsWhenSettled);
  });

  test("stops saying it is updating by itself when the polling starts to fail", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const routes: Record<string, StubResponse> = {
      ...ONLINE,
      [BACKTEST_PATHS.backtests]: successResponse([RUNNING_JOB]),
    };
    stubBackend(routes);
    renderWithProviders(<BacktestsDashboard />);
    expect(await jobsPanel().findByText("自動更新中")).toBeTruthy();

    routes[BACKTEST_PATHS.backtests] = BACKEND_UNREACHABLE_RESPONSE;
    await act(() => vi.advanceTimersByTimeAsync(BACKTEST_ACTIVE_POLL_INTERVAL_MS));

    expect(await jobsPanel().findByText(/無法更新，顯示的是先前取得的資料/)).toBeTruthy();
    expect(jobsPanel().queryByText("自動更新中")).toBeNull();
    expect(jobsPanel().getByText("階段：撮合交易 Simulating")).toBeTruthy();
  });
});
