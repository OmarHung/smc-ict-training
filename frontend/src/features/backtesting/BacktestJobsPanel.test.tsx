// @vitest-environment happy-dom
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test, vi } from "vitest";

import type { ResourceView } from "@/lib/resourceView";
import {
  ALREADY_SUCCEEDED_RESPONSE,
  BACKTEST_JOBS,
  BACKTEST_PATHS,
  backtestRetryPath,
  FAILED_JOB,
  IN_SAMPLE_JOB,
  OUT_OF_SAMPLE_JOB,
  PENDING_JOB,
  RETRIED_JOB,
  RULE_JOB,
  RUNNING_JOB,
  TOO_MANY_ACTIVE_RESPONSE,
} from "@/test/backtestFixtures";
import { BACKEND_UNREACHABLE } from "@/test/fixtures";
import { renderWithProviders } from "@/test/renderWithProviders";
import { stubBackend, successResponse } from "@/test/stubBackend";
import type { BacktestJob } from "@/types/backtest";

import { BacktestJobsPanel } from "./BacktestJobsPanel";

vi.mock("next/link", () => import("@/test/LinkStub"));

const COSTS_NOTE = "以下績效皆已扣除交易成本（手續費、滑價與點差、資金費率）。";
const EXPECTED_R = "規則 + expected-r-lgbm v4（分數 ≥ 0）";
const NO_TRADES = "規則 + setup-outcome-lr v4（分數 ≥ 0.4）";

type PanelOptions = {
  view?: ResourceView<readonly BacktestJob[]>;
  isPolling?: boolean;
  onRetry?: () => void;
};

function ready(jobs: readonly BacktestJob[]): ResourceView<readonly BacktestJob[]> {
  return { kind: "ready", data: jobs, refreshError: null };
}

function renderPanel({
  view = ready(BACKTEST_JOBS),
  isPolling = false,
  onRetry = vi.fn(),
}: PanelOptions = {}) {
  renderWithProviders(<BacktestJobsPanel isPolling={isPolling} onRetry={onRetry} view={view} />);
}

function rowOf(text: string): HTMLElement {
  const row = screen.getByText(text).closest("tr");
  if (row === null) {
    throw new Error(`找不到 ${text} 的那一列`);
  }
  return row;
}

function cellsOf(text: string): (string | null)[] {
  return within(rowOf(text))
    .getAllByRole("cell")
    .map((cell) => cell.textContent);
}

/** 某個回測底下的策略摘要表格。 */
function strategiesOf(job: BacktestJob) {
  return within(screen.getByRole("group", { name: `${job.name} 的策略摘要` }));
}

/** 某個回測底下、指定策略那一列的儲存格。 */
function strategyCells(job: BacktestJob, label: string): HTMLElement[] {
  const row = strategiesOf(job).getByText(label).closest("tr");
  if (row === null) {
    throw new Error(`找不到 ${job.name} 的策略 ${label}`);
  }
  return within(row).getAllByRole("cell");
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("BacktestJobsPanel", () => {
  test("lists each backtest with its name, time, range, symbols and status", () => {
    renderPanel({ view: ready([RULE_JOB]) });

    expect(cellsOf(RULE_JOB.name).slice(0, 4)).toEqual([
      "rule-2026-all-setups2026-12-26 04:22:41 UTC",
      "2026-01-15 00:00 UTC→ 2026-12-25 00:00 UTC",
      "BTC-USDT-SWAPETH-USDT-SWAP",
      "完成",
    ]);
  });

  test("says how many times a backtest ran only when it ran more than once", () => {
    renderPanel({ view: ready([RULE_JOB, { ...PENDING_JOB, attempts: 3 }]) });

    expect(cellsOf(RULE_JOB.name)[3]).toBe("完成");
    expect(cellsOf(PENDING_JOB.name)[3]).toBe("等待中第 3 次執行");
  });

  test("links the name and the view action of a backtest to its detail page", () => {
    renderPanel({ view: ready([RULE_JOB]) });

    const row = within(rowOf(RULE_JOB.name));
    const hrefs = [
      row.getByRole("link", { name: RULE_JOB.name }),
      row.getByRole("link", { name: `檢視 ${RULE_JOB.name}` }),
    ].map((link) => link.getAttribute("href"));
    expect(hrefs).toEqual([`/backtests/${RULE_JOB.id}`, `/backtests/${RULE_JOB.id}`]);
  });

  test("shows the stage a running backtest has reached", () => {
    renderPanel({ view: ready([RUNNING_JOB]) });

    expect(cellsOf(RUNNING_JOB.name)[3]).toBe("執行中階段：撮合交易 Simulating");
  });

  test("shows no stage for a backtest that has none", () => {
    renderPanel({ view: ready([PENDING_JOB]) });

    expect(cellsOf(PENDING_JOB.name)[3]).toBe("等待中");
    expect(screen.queryByText(/階段：/)).toBeNull();
  });

  test("shows where a failed backtest stopped and the error the backend recorded", () => {
    renderPanel({ view: ready([FAILED_JOB]) });

    expect(cellsOf(FAILED_JOB.name)[3]).toBe("失敗階段：偵測 Setup Detecting");
    expect(screen.getByText("BTC-USDT-SWAP 的 5m K 線在回測範圍內沒有資料")).toBeTruthy();
  });

  test("shows no strategies for a backtest that has not produced results yet", () => {
    renderPanel({ view: ready([PENDING_JOB, RUNNING_JOB, FAILED_JOB]) });

    expect(screen.queryByRole("group", { name: /的策略摘要/ })).toBeNull();
    expect(screen.queryByText(COSTS_NOTE)).toBeNull();
  });

  test("lists every strategy of a finished backtest right under it for comparison", () => {
    renderPanel({ view: ready([OUT_OF_SAMPLE_JOB]) });

    const strategies = strategiesOf(OUT_OF_SAMPLE_JOB);
    const rows = strategies.getAllByRole("row").slice(1);
    expect(
      rows.map((row) =>
        within(row)
          .getAllByRole("cell")
          .map((cell) => cell.textContent),
      ),
    ).toEqual([
      ["純規則策略", "106", "-1,163.45", "-11.63%", "16.08%", "34.9%", "0.79", "-0.23 R", "-3.21", "基準"],
      [
        "規則 + setup-outcome-lgbm v4（分數 ≥ 0.3）",
        "71",
        "-1,453.10",
        "-14.53%",
        "16.25%",
        "31.0%",
        "0.64",
        "-0.32 R",
        "-4.64",
        "看不出差別",
      ],
      [
        "規則 + setup-outcome-lr v4（分數 ≥ 0.3）",
        "74",
        "-1,885.59",
        "-18.86%",
        "20.53%",
        "27.0%",
        "0.52",
        "-0.48 R",
        "-7.02",
        "看不出差別",
      ],
      [EXPECTED_R, "43", "+222.21", "+2.22%", "10.36%", "39.5%", "1.09", "+0.07 R", "0.84", "看不出差別"],
    ]);
  });

  test("says next to every strategy summary that trading costs have been deducted", () => {
    renderPanel();

    const notes = screen.getAllByRole("note").map((note) => note.textContent);
    expect(notes).toEqual([COSTS_NOTE, COSTS_NOTE, COSTS_NOTE]);
  });

  test("flags the in-sample result next to its figures and does not colour it as a profit", () => {
    renderPanel({ view: ready([IN_SAMPLE_JOB]) });

    const cells = strategyCells(IN_SAMPLE_JOB, EXPECTED_R);
    expect(cells[0]?.textContent).toBe(`${EXPECTED_R}含樣本內 135 / 183 筆：績效高估`);
    expect(cells[3]?.textContent).toBe("+230.17%");
    expect(cells[3]?.querySelector(".text-positive-ink")).toBeNull();
    expect(cells[2]?.querySelector(".text-positive-ink")).toBeNull();
    expect(cells[9]?.textContent).toBe("資料不足，不下結論");
  });

  test("shows dashes and a no-trades mark for a strategy that never traded", () => {
    renderPanel({ view: ready([IN_SAMPLE_JOB]) });

    const cells = strategyCells(IN_SAMPLE_JOB, NO_TRADES).map((cell) => cell.textContent);
    expect(cells[0]).toBe(`${NO_TRADES}沒有任何交易`);
    expect(cells.slice(5, 9)).toEqual(["—", "—", "—", "—"]);
  });

  test("offers no retry for a backtest that has succeeded", () => {
    renderPanel({ view: ready([RULE_JOB]) });

    expect(screen.queryByRole("button", { name: "重新執行" })).toBeNull();
    expect(screen.queryByRole("button", { name: "重新派送" })).toBeNull();
  });

  test.each([
    ["waiting", PENDING_JOB],
    ["running", RUNNING_JOB],
  ])("calls the retry of a backtest that is still %s a redispatch", (_label, job) => {
    renderPanel({ view: ready([job]) });

    expect(screen.getByRole("button", { name: "重新派送" })).toBeTruthy();
  });

  test("reruns a failed backtest through the backend", async () => {
    const user = userEvent.setup();
    const fetchMock = stubBackend({
      [backtestRetryPath(FAILED_JOB.id)]: successResponse(RETRIED_JOB, 202),
      [BACKTEST_PATHS.backtests]: successResponse([RETRIED_JOB]),
    });
    renderPanel({ view: ready([FAILED_JOB]) });

    await user.click(screen.getByRole("button", { name: "重新執行" }));

    const retry = fetchMock.mock.calls.find(([path]) => path === backtestRetryPath(FAILED_JOB.id));
    expect(retry?.[1]?.method).toBe("POST");
    expect(screen.queryByRole("alert")).toBeNull();
  });

  test("says the request is on its way and holds the other retries until it answers", async () => {
    const user = userEvent.setup();
    vi.stubGlobal(
      "fetch",
      vi.fn(() => new Promise<Response>(() => {})),
    );
    renderPanel({ view: ready([FAILED_JOB, PENDING_JOB]) });

    await user.click(screen.getByRole("button", { name: "重新執行" }));

    const busy = await screen.findByRole("button", { name: "重新執行中…" });
    expect(busy.hasAttribute("disabled")).toBe(true);
    expect(screen.getByRole("button", { name: "重新派送" }).hasAttribute("disabled")).toBe(true);
  });

  test("shows the reason under the row when the backend refuses the retry", async () => {
    const user = userEvent.setup();
    const stale: BacktestJob = { ...RULE_JOB, status: "running", results: [] };
    stubBackend({
      [backtestRetryPath(stale.id)]: ALREADY_SUCCEEDED_RESPONSE,
      [BACKTEST_PATHS.backtests]: successResponse([RULE_JOB]),
    });
    renderPanel({ view: ready([stale, PENDING_JOB]) });

    await user.click(within(rowOf(stale.name)).getByRole("button", { name: "重新派送" }));

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("重新執行失敗");
    expect(alert.textContent).toContain("已經完成，結果已經存下來；要換設定或資料，請建立新的回測");
    expect(alert.textContent).toContain("BACKTEST_ALREADY_SUCCEEDED · HTTP 409");
    expect(screen.getAllByRole("alert")).toHaveLength(1);
  });

  test("says the queue is full, in the backend's words, when a retry is refused for that reason", async () => {
    const user = userEvent.setup();
    stubBackend({
      [backtestRetryPath(FAILED_JOB.id)]: TOO_MANY_ACTIVE_RESPONSE,
      [BACKTEST_PATHS.backtests]: successResponse([FAILED_JOB]),
    });
    renderPanel({ view: ready([FAILED_JOB]) });

    await user.click(screen.getByRole("button", { name: "重新執行" }));

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toBe(
      "重新執行失敗等待中與執行中的回測已經有 20 個（上限 20 個）：請等它們完成再建立新的回測TOO_MANY_ACTIVE_BACKTESTS · HTTP 429",
    );
  });

  test("says the list is refreshing by itself while a backtest is in progress", () => {
    renderPanel({ view: ready([RUNNING_JOB]), isPolling: true });

    expect(screen.getByText("自動更新中")).toBeTruthy();
  });

  test("shows how many backtests are listed when nothing is in progress", () => {
    renderPanel();

    expect(screen.getByText(/最近/).textContent).toBe("最近 3 個回測");
  });

  test("shows placeholders and no values while loading", () => {
    renderPanel({ view: { kind: "loading" } });

    expect(screen.getByRole("region", { name: "回測 Backtests" }).getAttribute("aria-busy")).toBe(
      "true",
    );
    expect(screen.queryByText("完成")).toBeNull();
    expect(screen.queryAllByRole("link")).toHaveLength(0);
  });

  test("says the backtests could not be loaded and offers a retry", async () => {
    const user = userEvent.setup();
    const onRetry = vi.fn();
    renderPanel({
      view: { kind: "error", error: BACKEND_UNREACHABLE, lastSuccessAt: null },
      onRetry,
    });

    await user.click(screen.getByRole("button", { name: "重試" }));

    expect(screen.getByText("無法取得回測")).toBeTruthy();
    expect(onRetry).toHaveBeenCalledOnce();
  });

  test("says so when there are no backtests yet and counts nothing", () => {
    renderPanel({ view: ready([]) });

    expect(screen.getByText("還沒有任何回測。用「建立回測」表單開始第一個。")).toBeTruthy();
    expect(screen.queryByText(/最近/)).toBeNull();
  });

  test("folds the older backtests away until asked for", async () => {
    const user = userEvent.setup();
    const many = Array.from({ length: 10 }, (_, index) => ({
      ...PENDING_JOB,
      id: `job-${index}`,
      name: `backtest-${index}`,
    }));
    renderPanel({ view: ready(many) });
    expect(screen.queryByText("backtest-9")).toBeNull();

    await user.click(screen.getByRole("button", { name: "顯示全部 10 筆" }));

    expect(screen.getByText("backtest-9")).toBeTruthy();
  });
});
