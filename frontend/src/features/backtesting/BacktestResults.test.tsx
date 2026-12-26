// @vitest-environment happy-dom
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test, vi } from "vitest";

import {
  BACKTEST_OPTIONS,
  EXPECTED_R_VARIANT,
  FAILED_DETAIL,
  IN_SAMPLE_DETAIL,
  LGBM_VARIANT,
  PENDING_DETAIL,
  RULE_DETAIL,
  RULE_VARIANT,
} from "@/test/backtestFixtures";
import { renderWithProviders } from "@/test/renderWithProviders";
import type { BacktestDetail, BacktestResult } from "@/types/backtest";

import { BacktestResults } from "./BacktestResults";

// 四個面板由別的元件負責；這裡只確認這一頁把哪個回測、哪個策略交給它們。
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
  TradesPanel: ({ job, result }: { job: BacktestDetail; result: BacktestResult }) => (
    <section aria-label="交易明細">
      <p>
        {job.id} · {result.variant}
      </p>
      <input aria-label="交易的篩選" />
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
const COMPARISON = "策略比較 Comparison";
const PROGRESS = "回測結果 Results";
const EXPECTED_R = "規則 + expected-r-lgbm v4（分數 ≥ 0）";
const FEW_TRADES = "規則 + setup-outcome-lgbm v4（分數 ≥ 0.4）";

function results(job: BacktestDetail, dimensions: readonly string[] | null = null) {
  return <BacktestResults dimensions={dimensions} isPolling={false} job={job} />;
}

function panelText(name: (typeof PANELS)[number]): string | null {
  return screen.getByRole("region", { name }).textContent;
}

/** 畫面上每個區塊的名稱，依出現的順序：卡片用標題命名，替身用 aria-label。 */
function regionNames(): (string | null | undefined)[] {
  return screen
    .getAllByRole("region")
    .map((region) => region.getAttribute("aria-label") ?? region.querySelector("h2")?.textContent);
}

function selectedVariants(): string[] {
  return screen
    .getAllByRole<HTMLInputElement>("radio")
    .filter((radio) => radio.checked)
    .map((radio) => radio.value);
}

/** 交易明細替身裡的輸入框：代表面板自己的畫面狀態（篩選、頁數…）。 */
function tradeFilter(): HTMLInputElement {
  return screen.getByRole<HTMLInputElement>("textbox", { name: "交易的篩選" });
}

describe("BacktestResults", () => {
  test.each([
    ["pending", PENDING_DETAIL],
    ["failed", FAILED_DETAIL],
  ])("only explains the state of a %s backtest and shows none of the reports", (_status, job) => {
    renderWithProviders(results(job));

    expect(screen.getByRole("region", { name: PROGRESS })).toBeTruthy();
    expect(screen.queryByRole("region", { name: COMPARISON })).toBeNull();
    expect(screen.queryByRole("radio")).toBeNull();
    for (const panel of PANELS) {
      expect(screen.queryByRole("region", { name: panel })).toBeNull();
    }
  });

  test("tells the progress card whether the page is still polling", () => {
    renderWithProviders(<BacktestResults dimensions={null} isPolling job={PENDING_DETAIL} />);

    const progress = within(screen.getByRole("region", { name: PROGRESS }));
    expect(progress.getByText("自動更新中")).toBeTruthy();
  });

  test("starts on the baseline: comparison first, then its report, equity, trades and groups", () => {
    render(results(IN_SAMPLE_DETAIL, BACKTEST_OPTIONS.dimensions));

    expect(screen.getByRole("region", { name: COMPARISON })).toBeTruthy();
    expect(screen.queryByRole("region", { name: PROGRESS })).toBeNull();
    expect(selectedVariants()).toEqual([RULE_VARIANT]);
    expect(panelText("績效報告")).toBe(RULE_VARIANT);
    expect(panelText("權益曲線")).toBe(`${IN_SAMPLE_DETAIL.id} · ${RULE_VARIANT}`);
    expect(panelText("交易明細")).toBe(`${IN_SAMPLE_DETAIL.id} · ${RULE_VARIANT}`);
    expect(panelText("分組績效")).toBe(
      `${IN_SAMPLE_DETAIL.id} · ${RULE_VARIANT} · ${BACKTEST_OPTIONS.dimensions.join(",")}`,
    );
    expect(BACKTEST_OPTIONS.dimensions).toContain("exit_reason");
  });

  test("puts the comparison and the strategy switcher above the reports", () => {
    render(results(IN_SAMPLE_DETAIL));

    expect(regionNames()).toEqual([COMPARISON, "檢視的策略 Strategy", ...PANELS]);
  });

  test("hands the other strategy to every panel when it is picked", async () => {
    render(results(IN_SAMPLE_DETAIL));

    await userEvent.click(screen.getByRole("radio", { name: EXPECTED_R }));

    expect(selectedVariants()).toEqual([EXPECTED_R_VARIANT]);
    expect(panelText("績效報告")).toBe(EXPECTED_R_VARIANT);
    expect(panelText("權益曲線")).toBe(`${IN_SAMPLE_DETAIL.id} · ${EXPECTED_R_VARIANT}`);
    expect(panelText("交易明細")).toBe(`${IN_SAMPLE_DETAIL.id} · ${EXPECTED_R_VARIANT}`);
    expect(panelText("分組績效")).toBe(
      `${IN_SAMPLE_DETAIL.id} · ${EXPECTED_R_VARIANT} · 維度未知`,
    );
  });

  test("can switch from one ai strategy to another and back to the baseline", async () => {
    render(results(IN_SAMPLE_DETAIL));

    await userEvent.click(screen.getByRole("radio", { name: EXPECTED_R }));
    await userEvent.click(screen.getByRole("radio", { name: FEW_TRADES }));
    expect(panelText("績效報告")).toBe(LGBM_VARIANT);

    await userEvent.click(screen.getByRole("radio", { name: "純規則策略" }));
    expect(panelText("績效報告")).toBe(RULE_VARIANT);
  });

  test("starts the panels afresh for the other strategy instead of carrying their state over", async () => {
    render(results(IN_SAMPLE_DETAIL));
    await userEvent.type(tradeFilter(), "long");
    expect(tradeFilter().value).toBe("long");

    await userEvent.click(screen.getByRole("radio", { name: EXPECTED_R }));

    expect(tradeFilter().value).toBe("");
  });

  test("goes back to the baseline when the strategy being viewed is no longer in the results", async () => {
    const { rerender } = render(results(IN_SAMPLE_DETAIL));
    await userEvent.click(screen.getByRole("radio", { name: EXPECTED_R }));
    const withoutExpectedR: BacktestDetail = {
      ...IN_SAMPLE_DETAIL,
      results: IN_SAMPLE_DETAIL.results.filter((result) => result.variant !== EXPECTED_R_VARIANT),
    };

    rerender(results(withoutExpectedR));

    expect(selectedVariants()).toEqual([RULE_VARIANT]);
    expect(panelText("績效報告")).toBe(RULE_VARIANT);
  });

  test("shows the only strategy of a rule-only backtest", () => {
    render(results(RULE_DETAIL));

    expect(screen.getAllByRole("radio")).toHaveLength(1);
    expect(panelText("交易明細")).toBe(`${RULE_DETAIL.id} · ${RULE_VARIANT}`);
  });
});
