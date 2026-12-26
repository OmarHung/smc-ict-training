// @vitest-environment happy-dom
import { render, screen, within } from "@testing-library/react";
import { describe, expect, test } from "vitest";

import { PENDING_DETAIL, RULE_DETAIL } from "@/test/backtestFixtures";
import { backtestSourceDataSchema, type BacktestSourceData } from "@/types/backtest";

import { SourceDataSection } from "./SourceDataSection";

const SYMBOL = "BTC-USDT-SWAP";
const TIMEFRAME = "5m";
const CANDLES = "使用的 K 線";
const FUNDING = "使用的資金費率";
const NO_SOURCE = "這個回測還沒有記錄使用的資料：開始讀取市場資料之後才會有。";

type SeriesPatch = {
  bars?: number | null;
  missing_bars?: number | null;
  first_bar_time?: string | null;
  last_bar_time?: string | null;
};

function realSource(): BacktestSourceData {
  if (RULE_DETAIL.source_data === null) {
    throw new Error("樣本沒有資料來源");
  }
  return RULE_DETAIL.source_data;
}

/** 真實的資料來源，只改掉 BTC 5m 那一段的幾個欄位。 */
function withSeries(patch: SeriesPatch): BacktestSourceData {
  const source = realSource();
  const symbol = source.symbols?.[SYMBOL];
  const series = symbol?.series?.[TIMEFRAME];
  if (symbol === undefined || series === undefined) {
    throw new Error(`樣本沒有 ${SYMBOL} ${TIMEFRAME} 的 K 線`);
  }
  return {
    ...source,
    symbols: {
      ...source.symbols,
      [SYMBOL]: { ...symbol, series: { ...symbol.series, [TIMEFRAME]: { ...series, ...patch } } },
    },
  };
}

function renderSource(source: BacktestSourceData | null, version: string | null = null) {
  return render(
    <SourceDataSection job={{ source_data: source, source_data_version: version }} />,
  );
}

function rowsOf(label: string): HTMLElement[] {
  return within(screen.getByRole("group", { name: label })).getAllByRole("row").slice(1);
}

function cellsOf(row: HTMLElement | undefined): (string | null)[] {
  if (row === undefined) {
    throw new Error("表格沒有這一列");
  }
  return within(row)
    .getAllByRole("cell")
    .map((cell) => cell.textContent);
}

function factOf(label: string): string | null {
  const term = screen.getAllByText(label).find((element) => element.tagName === "DT");
  if (term === undefined) {
    throw new Error(`找不到「${label}」這一項`);
  }
  return term.nextElementSibling?.textContent ?? null;
}

/** BTC 5m 那一列的「缺漏根數」。 */
function missingBarsFigure(): Element {
  const figure = within(rowsOf(CANDLES)[0] as HTMLElement).getAllByRole("cell")[3]
    ?.firstElementChild;
  if (figure === null || figure === undefined) {
    throw new Error("找不到缺漏根數");
  }
  return figure;
}

describe("SourceDataSection", () => {
  test("shows the period that was read, where the warm-up began and the data checksum", () => {
    renderSource(RULE_DETAIL.source_data, RULE_DETAIL.source_data_version);

    expect(screen.getByRole("heading", { name: "使用的資料 Data" })).toBeTruthy();
    expect(factOf("資料範圍")).toBe("2026-01-15 00:00 UTC → 2026-12-25 00:00 UTC");
    expect(factOf("暖機起點 warmup_start")).toBe("2025-10-17 00:00 UTC");
    expect(factOf("撮合時間框架 execution_timeframe")).toBe("5m");
    expect(factOf("資料檢查碼 source_data_version")).toBe(
      "c22d57ce85148677a7e16e382f7af1ecca29d27e72f3839355e7ec9b3470d838",
    );
  });

  test("lists every candle series that was read with its bar count and its first and last bar", () => {
    renderSource(RULE_DETAIL.source_data);

    const rows = rowsOf(CANDLES);
    expect(rows).toHaveLength(8);
    expect(cellsOf(rows[0])).toEqual([
      "BTC-USDT-SWAP",
      "5m",
      "103,104",
      "0",
      "2026-01-01 00:00 UTC",
      "2026-12-24 23:55 UTC",
    ]);
    expect(cellsOf(rows[2]).slice(0, 5)).toEqual([
      "BTC-USDT-SWAP",
      "1H",
      "10,416",
      "0",
      "2025-10-17 00:00 UTC",
    ]);
    expect(cellsOf(rows[7]).slice(0, 3)).toEqual(["ETH-USDT-SWAP", "4H", "2,604"]);
  });

  test("lists how many funding rates each symbol had and over what period", () => {
    renderSource(RULE_DETAIL.source_data);

    expect(rowsOf(FUNDING).map(cellsOf)).toEqual([
      ["BTC-USDT-SWAP", "281", "2026-09-22 16:00 UTC", "2026-12-25 00:00 UTC"],
      ["ETH-USDT-SWAP", "281", "2026-09-22 16:00 UTC", "2026-12-25 00:00 UTC"],
    ]);
  });

  test("explains that the same settings on the same data give the same result", () => {
    renderSource(RULE_DETAIL.source_data);

    expect(screen.getByText(/資料檢查碼相同），會得到同一份結果/)).toBeTruthy();
    expect(screen.getByText(/不會自動下載/)).toBeTruthy();
  });

  test("shows a series without gaps in the ordinary colour", () => {
    renderSource(RULE_DETAIL.source_data);

    const figure = missingBarsFigure();
    expect(figure.textContent).toBe("0");
    expect(figure.className).not.toContain("text-warning");
  });

  test("marks a series with missing candles in amber", () => {
    renderSource(withSeries({ missing_bars: 12 }));

    const figure = missingBarsFigure();
    expect(figure.textContent).toBe("12");
    expect(figure.className).toContain("text-warning");
  });

  test("shows a dash, never zero, for what a series did not record", () => {
    renderSource(
      withSeries({ bars: null, missing_bars: null, first_bar_time: null, last_bar_time: null }),
    );

    expect(cellsOf(rowsOf(CANDLES)[0])).toEqual(["BTC-USDT-SWAP", "5m", "—", "—", "—", "—"]);
    expect(missingBarsFigure().className).not.toContain("text-warning");
  });

  test("shows a dash for the funding rates of a symbol that recorded none", () => {
    renderSource(backtestSourceDataSchema.parse({ symbols: { [SYMBOL]: {} } }));

    expect(rowsOf(FUNDING).map(cellsOf)).toEqual([["BTC-USDT-SWAP", "—", "—", "—"]]);
    expect(screen.getByText("資料來源沒有記錄任何 K 線。")).toBeTruthy();
  });

  test("says so when the source recorded no candles and no funding rates", () => {
    renderSource(backtestSourceDataSchema.parse({}));

    expect(screen.getByText("資料來源沒有記錄任何 K 線。")).toBeTruthy();
    expect(screen.getByText("資料來源沒有記錄任何資金費率。")).toBeTruthy();
    expect(factOf("資料範圍")).toBe("— → —");
    expect(factOf("資料檢查碼 source_data_version")).toBe("—");
  });

  test("says a backtest that has not read any data has none, and shows no figures", () => {
    const { container } = renderSource(PENDING_DETAIL.source_data);

    expect(screen.getByText(NO_SOURCE)).toBeTruthy();
    expect(screen.queryByRole("group")).toBeNull();
    expect(container.querySelector("dl")).toBeNull();
    expect(container.querySelector(".figure")).toBeNull();
    expect(screen.queryByRole("heading", { name: "K 線 Candles" })).toBeNull();
  });
});
