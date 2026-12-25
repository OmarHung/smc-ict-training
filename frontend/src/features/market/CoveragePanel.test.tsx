// @vitest-environment happy-dom
import { render, screen, within } from "@testing-library/react";
import { describe, expect, test, vi } from "vitest";

import type { ResourceView } from "@/lib/resourceView";
import { BACKEND_UNREACHABLE } from "@/test/fixtures";
import { COVERAGE } from "@/test/marketFixtures";
import type { Coverage } from "@/types/market";

import { CoveragePanel } from "./CoveragePanel";

function renderPanel(view: ResourceView<readonly Coverage[]>) {
  return render(<CoveragePanel onRetry={vi.fn()} view={view} />);
}

function rowTexts(): string[][] {
  return screen
    .getAllByRole("row")
    .slice(1)
    .map((row) => within(row).getAllByRole("cell").map((cell) => cell.textContent ?? ""));
}

describe("CoveragePanel", () => {
  test("lists the range and row counts of every series, shortest timeframe first", () => {
    renderPanel({ kind: "ready", data: COVERAGE, refreshError: null });

    expect(rowTexts()).toEqual([
      ["BTC-USDT-SWAPokx", "15m", "2026-01-01 00:00 UTC", "2026-12-25 15:45 UTC", "34,432", "34,431"],
      ["BTC-USDT-SWAPokx", "1H", "2024-01-01 00:00 UTC", "2026-12-25 16:00 UTC", "26,153", "26,152"],
      ["BTC-USDT-SWAPokx", "1D", "2024-01-01 00:00 UTC", "2026-12-25 00:00 UTC", "1,090", "1,089"],
      ["ETH-USDT-SWAPokx", "1H", "2024-01-01 00:00 UTC", "2026-12-25 15:00 UTC", "26,152", "26,151"],
    ]);
  });

  test("shows the total worked out from the rows beside the title", () => {
    renderPanel({ kind: "ready", data: COVERAGE, refreshError: null });

    expect(screen.getByText(/^共/).textContent).toBe("共 87,827 根");
  });

  test("shows no numbers while loading", () => {
    renderPanel({ kind: "loading" });

    expect(screen.queryAllByRole("cell")).toHaveLength(0);
    expect(screen.queryByText(/^共/)).toBeNull();
    expect(screen.getByRole("region", { name: "覆蓋範圍 Coverage" }).getAttribute("aria-busy")).toBe(
      "true",
    );
  });

  test("says nothing has been collected when the backend returns an empty list", () => {
    renderPanel({ kind: "ready", data: [], refreshError: null });

    expect(screen.getByText(/資料庫裡還沒有任何 K 線/)).toBeTruthy();
    expect(screen.queryByRole("table")).toBeNull();
    expect(screen.queryByText(/^共/)).toBeNull();
  });

  test("explains that coverage could not be read when the backend is unreachable", () => {
    renderPanel({ kind: "error", error: BACKEND_UNREACHABLE, lastSuccessAt: null });

    expect(screen.getByText("無法取得資料覆蓋範圍")).toBeTruthy();
    expect(screen.getByText("BACKEND_UNREACHABLE · HTTP 502")).toBeTruthy();
    expect(screen.queryByRole("table")).toBeNull();
  });
});
