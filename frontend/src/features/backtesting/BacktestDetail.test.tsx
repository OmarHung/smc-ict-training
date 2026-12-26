// @vitest-environment happy-dom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test, vi } from "vitest";

import { BACKTEST_QUERY_KEYS } from "@/hooks/useBacktests";
import {
  BACKTEST_NOT_FOUND_RESPONSE,
  BACKTEST_PATHS,
  backtestPath,
  backtestRetryPath,
  EXPECTED_R_VARIANT,
  FAILED_DETAIL,
  IN_SAMPLE_DETAIL,
  OUT_OF_SAMPLE_DETAIL,
  PENDING_DETAIL,
  RAW_IN_SAMPLE_DETAIL,
  RAW_OPTIONS,
  RAW_OUT_OF_SAMPLE_DETAIL,
  RAW_RULE_DETAIL,
  RETRIED_JOB,
  RULE_DETAIL,
  RULE_VARIANT,
  RUNNING_JOB,
} from "@/test/backtestFixtures";
import { renderWithProviders } from "@/test/renderWithProviders";
import {
  BACKEND_UNREACHABLE_RESPONSE,
  countRequests,
  stubBackend,
  successResponse,
  type StubResponse,
} from "@/test/stubBackend";
import type { BacktestDetail as BacktestDetailData, BacktestResult } from "@/types/backtest";

import { BacktestDetail } from "./BacktestDetail";

vi.mock("next/link", () => import("@/test/LinkStub"));

// 四個面板各有自己的測試；這裡只確認這一頁把哪個回測、哪個策略與哪些維度交給它們。
vi.mock("./PerformanceReport", () => ({
  PerformanceReport: ({ result }: { result: BacktestResult }) => (
    <section aria-label="績效報告">{result.variant}</section>
  ),
}));
vi.mock("./EquityPanel", () => ({
  EquityPanel: ({ jobId, result }: { jobId: string; result: BacktestResult }) => (
    <section aria-label="權益曲線">
      {jobId} · {result.variant}
    </section>
  ),
}));
vi.mock("./TradesPanel", () => ({
  TradesPanel: ({ job, result }: { job: BacktestDetailData; result: BacktestResult }) => (
    <section aria-label="交易明細">
      {job.id} · {result.variant}
    </section>
  ),
}));
vi.mock("./GroupMetricsPanel", () => ({
  GroupMetricsPanel: ({
    jobId,
    result,
    dimensions,
  }: {
    jobId: string;
    result: BacktestResult;
    dimensions: readonly string[] | null;
  }) => (
    <section aria-label="分組績效">
      {jobId} · {result.variant} · {dimensions === null ? "維度未知" : dimensions.join(",")}
    </section>
  ),
}));

const PANELS = ["績效報告", "權益曲線", "交易明細", "分組績效"] as const;
const JOB_CARD = "回測工作 Backtest";
const COMPARISON = "策略比較 Comparison";
const PROGRESS = "回測結果 Results";
const NOT_FOUND = "找不到這個回測";
const POLLING = "自動更新中";
const DATA_WARNINGS = "資料的提醒";
const DIMENSIONS = "overall,direction,symbol,definition,session,trend,volatility,month,exit_reason";
const EXPECTED_R = "規則 + expected-r-lgbm v4（分數 ≥ 0）";
const MISSING_ID = "00000000-0000-4000-8000-000000000000";

const RUNNING_DETAIL: BacktestDetailData = { ...PENDING_DETAIL, ...RUNNING_JOB, results: [] };
const RETRIED_DETAIL: BacktestDetailData = { ...FAILED_DETAIL, ...RETRIED_JOB, results: [] };

type Routes = Record<string, StubResponse>;

/** 後端正常時這一頁會讀的兩個端點：回測的明細，以及分組績效可以切換的維度。 */
function routesFor(jobId: string, detail: unknown): Routes {
  return {
    [backtestPath(jobId)]: successResponse(detail),
    [BACKTEST_PATHS.options]: successResponse(RAW_OPTIONS),
  };
}

function renderDetail(jobId: string, routes: Routes) {
  const fetchMock = stubBackend(routes);
  renderWithProviders(<BacktestDetail jobId={jobId} />);
  return fetchMock;
}

/** 後端有這個回測時的畫面；`raw` 是後端回應的原樣，沒有給就用 `job` 本身。 */
function renderJob(job: BacktestDetailData, raw: unknown = job) {
  return renderDetail(job.id, routesFor(job.id, raw));
}

/** 標題換成回測的名稱，代表明細已經讀到了。 */
function findTitle(name: string): Promise<HTMLElement> {
  return screen.findByRole("heading", { level: 1, name });
}

function title(): string | null {
  return screen.getByRole("heading", { level: 1 }).textContent;
}

/** 標題下方的那一句話。 */
function summary(): string | null | undefined {
  return screen.getByRole("heading", { level: 1 }).nextElementSibling?.textContent;
}

function panelText(name: (typeof PANELS)[number]): string | null {
  return screen.getByRole("region", { name }).textContent;
}

function expectNoReports() {
  expect(screen.queryByRole("region", { name: COMPARISON })).toBeNull();
  expect(screen.queryByRole("radio")).toBeNull();
  for (const panel of PANELS) {
    expect(screen.queryByRole("region", { name: panel })).toBeNull();
  }
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("BacktestDetail", () => {
  test("says the backtest is loading and shows nothing that depends on it yet", () => {
    renderJob(RULE_DETAIL, RAW_RULE_DETAIL);

    expect(title()).toBe("回測明細 Backtest");
    expect(summary()).toBe("正在讀取回測…");
    const card = screen.getByRole("region", { name: JOB_CARD });
    expect(card.getAttribute("aria-busy")).toBe("true");
    expect(within(card).getByRole("status").textContent).toBe("正在讀取回測…");
    expect(screen.queryByRole("region", { name: PROGRESS })).toBeNull();
    expectNoReports();
  });

  test("names the backtest, shows its settings and data, then the comparison and the reports of the baseline", async () => {
    renderJob(RULE_DETAIL, RAW_RULE_DETAIL);

    expect(await findTitle("回測 rule-2026-all-setups")).toBeTruthy();
    expect(summary()).toBe("回測已完成，共 1 個策略。");
    const card = within(screen.getByRole("region", { name: JOB_CARD }));
    expect(card.getByText("完成", { selector: "header span" })).toBeTruthy();
    expect(card.getByRole("heading", { name: "設定 Spec" })).toBeTruthy();
    expect(card.getByRole("group", { name: "使用的 K 線" })).toBeTruthy();
    expect(screen.getByRole("region", { name: COMPARISON })).toBeTruthy();
    expect(panelText("績效報告")).toBe(RULE_VARIANT);
    expect(panelText("權益曲線")).toBe(`${RULE_DETAIL.id} · ${RULE_VARIANT}`);
    expect(panelText("交易明細")).toBe(`${RULE_DETAIL.id} · ${RULE_VARIANT}`);
    expect(screen.queryByRole("region", { name: PROGRESS })).toBeNull();
  });

  test("shows the data warnings of the job without any interaction", async () => {
    renderJob(RULE_DETAIL, RAW_RULE_DETAIL);

    const warnings = within(await screen.findByRole("note", { name: DATA_WARNINGS }));
    expect(warnings.getAllByRole("listitem").map((item) => item.textContent)).toEqual(
      RULE_DETAIL.warnings,
    );
    expect(warnings.getByText(/^資金費率的資料不完整/)).toBeTruthy();
  });

  test("gives the group panel the dimensions the backend offers", async () => {
    renderJob(RULE_DETAIL, RAW_RULE_DETAIL);

    await screen.findByRole("region", { name: "分組績效" });
    await waitFor(() =>
      expect(panelText("分組績效")).toBe(`${RULE_DETAIL.id} · ${RULE_VARIANT} · ${DIMENSIONS}`),
    );
  });

  test("still shows the backtest when the dimensions cannot be fetched", async () => {
    const fetchMock = renderDetail(RULE_DETAIL.id, {
      ...routesFor(RULE_DETAIL.id, RAW_RULE_DETAIL),
      [BACKTEST_PATHS.options]: BACKEND_UNREACHABLE_RESPONSE,
    });

    await screen.findByRole("region", { name: "分組績效" });
    await waitFor(() => expect(countRequests(fetchMock, BACKTEST_PATHS.options)).toBe(1));
    expect(panelText("分組績效")).toBe(`${RULE_DETAIL.id} · ${RULE_VARIANT} · 維度未知`);
    expect(panelText("績效報告")).toBe(RULE_VARIANT);
  });

  test("hands the other strategy to every panel when it is picked", async () => {
    renderJob(IN_SAMPLE_DETAIL, RAW_IN_SAMPLE_DETAIL);
    expect(await findTitle("回測 ai-filter-2026-apr-dec")).toBeTruthy();
    expect(summary()).toBe("回測已完成，共 4 個策略。");
    expect(panelText("績效報告")).toBe(RULE_VARIANT);

    await userEvent.click(screen.getByRole("radio", { name: EXPECTED_R }));

    expect(panelText("績效報告")).toBe(EXPECTED_R_VARIANT);
    expect(panelText("權益曲線")).toBe(`${IN_SAMPLE_DETAIL.id} · ${EXPECTED_R_VARIANT}`);
    expect(panelText("交易明細")).toBe(`${IN_SAMPLE_DETAIL.id} · ${EXPECTED_R_VARIANT}`);
    await waitFor(() =>
      expect(panelText("分組績效")).toBe(
        `${IN_SAMPLE_DETAIL.id} · ${EXPECTED_R_VARIANT} · ${DIMENSIONS}`,
      ),
    );
  });

  test("keeps the in-sample +230% marked and without a verdict on the detail page", async () => {
    renderJob(IN_SAMPLE_DETAIL, RAW_IN_SAMPLE_DETAIL);

    const comparison = within(await screen.findByRole("region", { name: COMPARISON }));
    expect(comparison.getAllByText("含樣本內 135 / 183 筆：績效高估")).toHaveLength(2);
    expect(comparison.getByText("+230.17%").className).not.toContain("text-positive-ink");
    expect(comparison.getAllByText("包含樣本內，不下結論").length).toBeGreaterThan(0);
  });

  test("shows the out-of-sample verdict of a backtest that ran entirely out of sample", async () => {
    renderJob(OUT_OF_SAMPLE_DETAIL, RAW_OUT_OF_SAMPLE_DETAIL);

    const comparison = within(await screen.findByRole("region", { name: COMPARISON }));
    expect(comparison.getAllByText("看不出差別").length).toBeGreaterThan(0);
    expect(comparison.getByText("+0.08 R（-0.50 R ～ +0.67 R）")).toBeTruthy();
    expect(comparison.getAllByText("留下 24 / 濾掉 82 / 新增 19")).toHaveLength(2);
    expect(screen.queryByRole("note", { name: DATA_WARNINGS })).toBeNull();
  });

  test("explains that a pending backtest has no results and shows no report or performance figure", async () => {
    renderJob(PENDING_DETAIL);

    const progress = await screen.findByRole("region", { name: PROGRESS });
    expect(title()).toBe("回測 rule-2026-pending");
    expect(summary()).toBe("回測在等待執行，還沒有結果。");
    expect(within(progress).getByRole("status").textContent).toBe(
      "回測在等待執行，還沒有任何結果。開始執行之後這裡會顯示目前的階段。",
    );
    expect(within(progress).getByText(POLLING)).toBeTruthy();
    expect(progress.querySelector(".figure")).toBeNull();
    expect(progress.textContent).not.toMatch(/\d%/);
    expectNoReports();
  });

  test("names the stage of a running backtest", async () => {
    renderJob(RUNNING_DETAIL);

    await screen.findByRole("region", { name: PROGRESS });
    expect(summary()).toBe("回測執行中（階段：撮合交易 Simulating），還沒有結果。");
    const card = within(screen.getByRole("region", { name: JOB_CARD }));
    expect(card.getByText("執行中", { selector: "header span" })).toBeTruthy();
    expectNoReports();
  });

  test("shows why a failed backtest failed and no report or performance figure", async () => {
    renderJob(FAILED_DETAIL);

    const progress = await screen.findByRole("region", { name: PROGRESS });
    expect(summary()).toBe("回測失敗，沒有結果。");
    expect(
      within(progress).getByText("BTC-USDT-SWAP 的 5m K 線在回測範圍內沒有資料").className,
    ).toContain("text-negative");
    expect(within(progress).queryByText(POLLING)).toBeNull();
    expect(progress.querySelector(".figure")).toBeNull();
    expectNoReports();
  });

  test("runs a failed backtest again and follows it back to pending", async () => {
    const routes: Routes = {
      ...routesFor(FAILED_DETAIL.id, FAILED_DETAIL),
      [backtestRetryPath(FAILED_DETAIL.id)]: successResponse(RETRIED_JOB),
    };
    const fetchMock = renderDetail(FAILED_DETAIL.id, routes);
    const retry = await screen.findByRole("button", { name: "重新執行" });
    routes[backtestPath(FAILED_DETAIL.id)] = successResponse(RETRIED_DETAIL);

    await userEvent.click(retry);

    await waitFor(() => expect(summary()).toBe("回測在等待執行，還沒有結果。"));
    expect(countRequests(fetchMock, backtestRetryPath(FAILED_DETAIL.id))).toBe(1);
    expect(countRequests(fetchMock, backtestPath(FAILED_DETAIL.id))).toBe(2);
    expect(await screen.findByRole("button", { name: "重新派送" })).toBeTruthy();
    expect(screen.queryByText("BTC-USDT-SWAP 的 5m K 線在回測範圍內沒有資料")).toBeNull();
  });

  test("says the backtest was not found and links back to the list", async () => {
    renderDetail(MISSING_ID, {
      [backtestPath(MISSING_ID)]: BACKTEST_NOT_FOUND_RESPONSE,
      [BACKTEST_PATHS.options]: successResponse(RAW_OPTIONS),
    });

    const card = within(await screen.findByRole("region", { name: NOT_FOUND }));
    expect(card.getByRole("status").textContent).toBe(
      `後端沒有編號 ${MISSING_ID} 的回測，請確認網址是否正確。`,
    );
    expect(card.getByText("找不到這個回測（NOT_FOUND · HTTP 404）")).toBeTruthy();
    expect(card.getByRole("link", { name: "返回回測清單" }).getAttribute("href")).toBe("/backtests");
    expect(title()).toBe("回測明細 Backtest");
    expect(summary()).toBe("找不到這個回測。");
    expect(screen.queryByRole("region", { name: JOB_CARD })).toBeNull();
    expect(screen.queryByRole("button", { name: "重試" })).toBeNull();
    expect(screen.queryByRole("region", { name: PROGRESS })).toBeNull();
    expectNoReports();
  });

  test("says the backtest cannot be fetched when the backend is down, and loads it on retry", async () => {
    const routes: Routes = {
      ...routesFor(RULE_DETAIL.id, RAW_RULE_DETAIL),
      [backtestPath(RULE_DETAIL.id)]: BACKEND_UNREACHABLE_RESPONSE,
    };
    renderDetail(RULE_DETAIL.id, routes);

    const card = within(await screen.findByRole("region", { name: JOB_CARD }));
    expect(await card.findByText("無法取得這個回測")).toBeTruthy();
    expect(card.getByText("BACKEND_UNREACHABLE · HTTP 502")).toBeTruthy();
    expect(summary()).toBe("目前無法取得這個回測。");
    expect(screen.queryByRole("region", { name: NOT_FOUND })).toBeNull();
    expectNoReports();

    routes[backtestPath(RULE_DETAIL.id)] = successResponse(RAW_RULE_DETAIL);
    await userEvent.click(card.getByRole("button", { name: "重試" }));

    expect(await findTitle("回測 rule-2026-all-setups")).toBeTruthy();
    expect(screen.getByRole("region", { name: COMPARISON })).toBeTruthy();
  });

  test("links back to the list of backtests from the header", async () => {
    renderJob(RULE_DETAIL, RAW_RULE_DETAIL);

    const link = screen.getByRole("link", { name: "返回回測清單" });
    expect(link.getAttribute("href")).toBe("/backtests");
    await screen.findByRole("region", { name: COMPARISON });
    expect(screen.getAllByRole("link", { name: "返回回測清單" })).toHaveLength(1);
  });

  test("fetches the backtest again when refresh is pressed", async () => {
    const fetchMock = renderJob(RULE_DETAIL, RAW_RULE_DETAIL);
    await screen.findByRole("region", { name: COMPARISON });
    expect(countRequests(fetchMock, backtestPath(RULE_DETAIL.id))).toBe(1);

    await userEvent.click(screen.getByRole("button", { name: "重新整理" }));

    await waitFor(() => expect(countRequests(fetchMock, backtestPath(RULE_DETAIL.id))).toBe(2));
  });

  test("also marks the trades, equity curve and group metrics of the backtest as out of date on refresh", async () => {
    stubBackend(routesFor(RULE_DETAIL.id, RAW_RULE_DETAIL));
    const queryClient = new QueryClient();
    const equityKey = BACKTEST_QUERY_KEYS.equity(RULE_DETAIL.id, RULE_VARIANT);
    const otherKey = BACKTEST_QUERY_KEYS.equity(IN_SAMPLE_DETAIL.id, RULE_VARIANT);
    queryClient.setQueryData(equityKey, []);
    queryClient.setQueryData(otherKey, []);
    render(
      <QueryClientProvider client={queryClient}>
        <BacktestDetail jobId={RULE_DETAIL.id} />
      </QueryClientProvider>,
    );
    await screen.findByRole("region", { name: COMPARISON });

    await userEvent.click(screen.getByRole("button", { name: "重新整理" }));

    expect(queryClient.getQueryState(equityKey)?.isInvalidated).toBe(true);
    expect(queryClient.getQueryState(otherKey)?.isInvalidated).toBe(false);
  });

  test("keeps showing the backtest and says it could not be updated when a refresh fails", async () => {
    const routes = routesFor(PENDING_DETAIL.id, PENDING_DETAIL);
    renderDetail(PENDING_DETAIL.id, routes);
    const progress = await screen.findByRole("region", { name: PROGRESS });
    expect(within(progress).getByText(POLLING)).toBeTruthy();
    routes[backtestPath(PENDING_DETAIL.id)] = BACKEND_UNREACHABLE_RESPONSE;

    await userEvent.click(screen.getByRole("button", { name: "重新整理" }));

    const card = within(screen.getByRole("region", { name: JOB_CARD }));
    expect(await card.findByText(/無法更新，顯示的是先前取得的資料/)).toBeTruthy();
    expect(title()).toBe("回測 rule-2026-pending");
    expect(card.getByRole("heading", { name: "工作 Job" })).toBeTruthy();
    // 輪詢失敗時不再宣稱「自動更新中」。
    expect(within(screen.getByRole("region", { name: PROGRESS })).queryByText(POLLING)).toBeNull();
  });
});
