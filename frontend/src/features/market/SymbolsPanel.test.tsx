// @vitest-environment happy-dom
import { render, screen, within } from "@testing-library/react";
import { describe, expect, test, vi } from "vitest";

import type { ResourceView } from "@/lib/resourceView";
import { BACKEND_UNREACHABLE } from "@/test/fixtures";
import { BTC_SYMBOL, MARKET_SYMBOLS, UNSYNCED_SYMBOL } from "@/test/marketFixtures";
import type { MarketSymbol } from "@/types/market";

import { NOT_SYNCED_LABEL, SymbolsPanel } from "./SymbolsPanel";

function renderPanel(view: ResourceView<readonly MarketSymbol[]>) {
  return render(<SymbolsPanel onRetry={vi.fn()} view={view} />);
}

function ready(data: readonly MarketSymbol[]): ResourceView<readonly MarketSymbol[]> {
  return { kind: "ready", data, refreshError: null };
}

function cellTexts(row: HTMLElement): string[] {
  return within(row).getAllByRole("cell").map((cell) => cell.textContent ?? "");
}

describe("SymbolsPanel", () => {
  test("shows the contract specification the exchange reported", () => {
    renderPanel(ready([BTC_SYMBOL]));

    const [, row] = screen.getAllByRole("row");
    expect(cellTexts(row)).toEqual([
      "BTC-USDT-SWAPokx · swap",
      "0.01 BTC",
      "0.1",
      "0.01",
      "0.01",
      "100 x",
      "2026-12-25 15:50:56 UTC",
    ]);
  });

  test("says not synced, never a default value, for every missing specification", () => {
    renderPanel(ready([UNSYNCED_SYMBOL]));

    const [, row] = screen.getAllByRole("row");
    const [symbol, ...specs] = cellTexts(row);
    expect(symbol).toBe("ETH-USDT-SWAPokx · swap");
    expect(specs).toEqual(Array.from({ length: 6 }, () => NOT_SYNCED_LABEL));
    expect(NOT_SYNCED_LABEL).toBe("尚未同步");
  });

  test("shows a zero the exchange reported instead of treating it as missing", () => {
    renderPanel(ready([{ ...BTC_SYMBOL, min_order_size: 0 }]));

    const [, row] = screen.getAllByRole("row");
    expect(cellTexts(row)[4]).toBe("0");
  });

  test("marks a symbol that is no longer active", () => {
    renderPanel(ready([{ ...BTC_SYMBOL, is_active: false }]));

    expect(screen.getByText(/已停用/)).toBeTruthy();
  });

  test("lists every symbol the backend returns", () => {
    renderPanel(ready(MARKET_SYMBOLS));

    expect(screen.getAllByRole("row")).toHaveLength(3);
  });

  test("says there are no symbols when the backend returns an empty list", () => {
    renderPanel(ready([]));

    expect(screen.getByText("後端沒有任何標的。")).toBeTruthy();
  });

  test("shows no specification while loading or when the backend is unreachable", () => {
    const { unmount } = renderPanel({ kind: "loading" });
    expect(screen.queryAllByRole("cell")).toHaveLength(0);
    unmount();

    renderPanel({ kind: "error", error: BACKEND_UNREACHABLE, lastSuccessAt: null });

    expect(screen.getByText("無法取得標的與合約規格")).toBeTruthy();
    expect(screen.queryByText(NOT_SYNCED_LABEL)).toBeNull();
  });
});
