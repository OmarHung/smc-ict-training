// @vitest-environment happy-dom
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test, vi } from "vitest";

import type { ResourceView } from "@/lib/resourceView";
import { BACKEND_UNREACHABLE } from "@/test/fixtures";
import { FAIL_REPORT, PASS_REPORT, QUALITY_REPORTS, WARN_REPORT } from "@/test/marketFixtures";
import type { QualityReport } from "@/types/market";

import { QualityReportsPanel } from "./QualityReportsPanel";

function renderPanel(view: ResourceView<readonly QualityReport[]>) {
  return render(<QualityReportsPanel onRetry={vi.fn()} view={view} />);
}

function ready(data: readonly QualityReport[]): ResourceView<readonly QualityReport[]> {
  return { kind: "ready", data, refreshError: null };
}

function cellTexts(row: HTMLElement): string[] {
  return within(row).getAllByRole("cell").map((cell) => cell.textContent ?? "");
}

describe("QualityReportsPanel", () => {
  test("shows the status and every count of a report", () => {
    renderPanel(ready([WARN_REPORT]));

    const [, row] = screen.getAllByRole("row");
    expect(cellTexts(row)).toEqual([
      "2026-12-25 16:14:21 UTC",
      "BTC-USDT-SWAP1H · okx",
      "警告",
      "2026-11-01 00:00 UTC→ 2026-12-01 00:00 UTC",
      "720",
      "715",
      "5",
      "0",
      "0",
      "1",
      "展開",
    ]);
  });

  test("counts the reports in each status beside the title, worst first", () => {
    renderPanel(ready(QUALITY_REPORTS));

    const counts = within(screen.getByRole("region", { name: "資料品質 Quality" }))
      .getAllByRole("listitem")
      .map((item) => item.textContent);
    expect(counts).toEqual(["失敗 1", "警告 1", "通過 1"]);
  });

  test("offers no detail for a clean report", () => {
    renderPanel(ready([PASS_REPORT]));

    expect(screen.queryByRole("button", { name: "展開" })).toBeNull();
  });

  test("expands a warning to show its gaps and the candle that should have closed", async () => {
    const user = userEvent.setup();
    renderPanel(ready([WARN_REPORT]));
    const toggle = screen.getByRole("button", { name: "展開" });

    await user.click(toggle);

    expect(toggle.getAttribute("aria-expanded")).toBe("true");
    const detail = document.getElementById(toggle.getAttribute("aria-controls") ?? "");
    expect(detail).not.toBeNull();
    const [gap, issue] = within(detail as HTMLElement).getAllByRole("listitem");
    expect(gap.textContent).toBe("2026-11-10 03:00 UTC → 2026-11-10 07:00 UTC缺 5 根");
    expect(issue.textContent).toBe(
      "2026-11-30 23:00 UTCstale_unclosed收盤時間已過，但尚未確認為已收盤",
    );
  });

  test("marks a stale unclosed candle as a warning and rejected data as an error", async () => {
    const user = userEvent.setup();
    renderPanel(ready([WARN_REPORT, FAIL_REPORT]));

    for (const toggle of screen.getAllByRole("button", { name: "展開" })) {
      await user.click(toggle);
    }

    expect(screen.getByText("stale_unclosed").className).toContain("text-warning");
    expect(screen.getByText("out_of_range").className).toContain("text-negative");
    expect(screen.getByText("unparsable_row").className).toContain("text-negative");
  });

  test("locates rejected candles by open time and unparsable rows by row number", async () => {
    const user = userEvent.setup();
    renderPanel(ready([FAIL_REPORT]));

    await user.click(screen.getByRole("button", { name: "展開" }));

    const issues = screen
      .getAllByRole("listitem")
      .map((item) => item.textContent)
      .filter((text) => text?.includes("_"));
    expect(issues).toEqual([
      "2026-11-05 12:00 UTCout_of_range數值超出可儲存的範圍",
      "第 42 列unparsable_row欄位數量不對",
    ]);
    expect(screen.getByText("這份報告沒有記錄缺漏區段。")).toBeTruthy();
  });

  test("collapses the detail again", async () => {
    const user = userEvent.setup();
    renderPanel(ready([WARN_REPORT]));

    await user.click(screen.getByRole("button", { name: "展開" }));
    await user.click(screen.getByRole("button", { name: "收合" }));

    expect(screen.queryByText("stale_unclosed")).toBeNull();
    expect(screen.getByRole("button", { name: "展開" }).getAttribute("aria-expanded")).toBe("false");
  });

  test("lists the latest eight reports until asked for all of them", async () => {
    const user = userEvent.setup();
    const reports = Array.from({ length: 10 }, (_, index) => ({ ...PASS_REPORT, id: index + 1 }));
    renderPanel(ready(reports));

    expect(screen.getAllByRole("row")).toHaveLength(9);
    await user.click(screen.getByRole("button", { name: "顯示全部 10 筆" }));

    expect(screen.getAllByRole("row")).toHaveLength(11);
    expect(screen.getByRole("button", { name: "只顯示最近 8 筆" })).toBeTruthy();
  });

  test("says there are no reports yet when the backend returns an empty list", () => {
    renderPanel(ready([]));

    expect(screen.getByText(/還沒有資料品質報告/)).toBeTruthy();
  });

  test("explains that the reports could not be read when the backend is unreachable", () => {
    renderPanel({ kind: "error", error: BACKEND_UNREACHABLE, lastSuccessAt: null });

    expect(screen.getByText("無法取得資料品質報告")).toBeTruthy();
    expect(screen.queryByRole("table")).toBeNull();
  });

  test("shows no counts while loading", () => {
    renderPanel({ kind: "loading" });

    expect(screen.queryAllByRole("cell")).toHaveLength(0);
  });
});
