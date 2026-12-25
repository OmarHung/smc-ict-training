// @vitest-environment happy-dom
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test, vi } from "vitest";

import type { ResourceView } from "@/lib/resourceView";
import { buildSnapshotPath } from "@/services/analysisApi";
import { ANALYSIS_PATHS, errorResponse, SNAPSHOT } from "@/test/analysisFixtures";
import { BACKEND_UNREACHABLE } from "@/test/fixtures";
import { MARKET_SYMBOLS } from "@/test/marketFixtures";
import { renderWithProviders } from "@/test/renderWithProviders";
import {
  BACKEND_UNREACHABLE_RESPONSE,
  stubBackend,
  successResponse,
} from "@/test/stubBackend";
import type { MarketSymbol } from "@/types/market";

import { SnapshotPanel } from "./SnapshotPanel";

const READY: ResourceView<readonly MarketSymbol[]> = {
  kind: "ready",
  data: MARKET_SYMBOLS,
  refreshError: null,
};

const ETH_PATH = buildSnapshotPath({ exchange: "okx", symbol: "ETH-USDT-SWAP" });

const NO_ANALYSIS = errorResponse(404, "NOT_FOUND", "ETH-USDT-SWAP 尚未有完成的分析");

function renderPanel(view: ResourceView<readonly MarketSymbol[]> = READY, onRetrySymbols = vi.fn()) {
  return renderWithProviders(<SnapshotPanel onRetrySymbols={onRetrySymbols} symbolsView={view} />);
}

function cellTexts(row: HTMLElement): string[] {
  return within(row).getAllByRole("cell").map((cell) => cell.textContent ?? "");
}

/** 資料列（不含表頭）；等到後端的內容畫出來才回傳。 */
async function findRows(): Promise<HTMLElement[]> {
  await screen.findAllByRole("cell");
  return screen.getAllByRole("row").slice(1);
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("SnapshotPanel", () => {
  test("lists every timeframe from the largest down, each with its own as_of", async () => {
    stubBackend({ [ANALYSIS_PATHS.snapshot]: successResponse(SNAPSHOT) });

    renderPanel();

    const rows = await findRows();
    expect(rows.map((row) => cellTexts(row).slice(0, 2))).toEqual([
      ["1D", "2026-12-25 00:00 UTC"],
      ["1H", "2026-12-25 16:00 UTC"],
      ["15m", "2026-12-25 16:45 UTC"],
    ]);
  });

  test("shows the structure, premium / discount and recent events of a timeframe", async () => {
    stubBackend({ [ANALYSIS_PATHS.snapshot]: successResponse(SNAPSHOT) });

    renderPanel();

    const [, hourly, quarter] = await findRows();
    expect(cellTexts(hourly).slice(2)).toEqual([
      "偏多 Bullish",
      "偏多 Bullish",
      "HH / HL",
      "Premium · 50.4%",
      "SSL",
      "無",
      "無",
      "偏空 Bearish",
      "無",
    ]);
    expect(cellTexts(quarter).slice(2)).toEqual([
      "偏空 Bearish",
      "偏空 Bearish",
      "LH / LL",
      "Discount · 20.5% · OTE",
      "SSL",
      "偏空 Bearish",
      "偏空 Bearish",
      "偏空 Bearish",
      "new_york_am, silver_bullet_am",
    ]);
  });

  test("shows a dash for what a timeframe does not know yet, and says when nothing happened recently", async () => {
    stubBackend({ [ANALYSIS_PATHS.snapshot]: successResponse(SNAPSHOT) });

    renderPanel();

    const [daily] = await findRows();
    expect(cellTexts(daily).slice(2)).toEqual([
      "偏空 Bearish",
      "—",
      "—",
      "—",
      "無",
      "無",
      "無",
      "無",
      "無",
    ]);
  });

  test("shows the overall bias and which timeframe decided it", async () => {
    stubBackend({ [ANALYSIS_PATHS.snapshot]: successResponse(SNAPSHOT) });

    renderPanel();

    const bias = await screen.findByText("整體偏向 market_bias");
    expect(bias.nextElementSibling?.textContent).toBe("偏空 Bearish以 1D 為準");
    expect(screen.getByText("最新的 as_of").nextElementSibling?.textContent).toBe(
      "2026-12-25 16:45 UTC",
    );
  });

  test("reminds the reader that the timeframes come from separate runs", async () => {
    stubBackend({ [ANALYSIS_PATHS.snapshot]: successResponse(SNAPSHOT) });

    renderPanel();

    expect(
      await screen.findByText("3 個時間框架，各自取最新完成的分析；每一列的 as_of 可能不同。"),
    ).toBeTruthy();
  });

  test("shows a dash when the overall bias is not known", async () => {
    stubBackend({
      [ANALYSIS_PATHS.snapshot]: successResponse({ ...SNAPSHOT, market_bias: null }),
    });

    renderPanel();

    const bias = await screen.findByText("整體偏向 market_bias");
    expect(bias.nextElementSibling?.textContent).toBe("—以 1D 為準");
  });

  test("reads the snapshot of another symbol when one is chosen", async () => {
    const user = userEvent.setup();
    const fetchMock = stubBackend({
      [ANALYSIS_PATHS.snapshot]: successResponse(SNAPSHOT),
      [ETH_PATH]: NO_ANALYSIS,
    });
    renderPanel();
    await findRows();

    await user.selectOptions(screen.getByRole("combobox", { name: "標的" }), "ETH-USDT-SWAP");

    expect(await screen.findByText("ETH-USDT-SWAP 還沒有完成的分析")).toBeTruthy();
    expect(fetchMock.mock.calls.map(([path]) => path)).toEqual([ANALYSIS_PATHS.snapshot, ETH_PATH]);
  });

  test("explains that nothing has been analysed yet, in the backend's words, and shows no table", async () => {
    stubBackend({
      [ANALYSIS_PATHS.snapshot]: errorResponse(404, "NOT_FOUND", "BTC-USDT-SWAP 尚未有完成的分析"),
    });

    renderPanel();

    expect(await screen.findByText("BTC-USDT-SWAP 還沒有完成的分析")).toBeTruthy();
    expect(screen.getByText("BTC-USDT-SWAP 尚未有完成的分析")).toBeTruthy();
    expect(screen.queryByRole("table")).toBeNull();
    expect(screen.queryByText(/Bullish|Bearish/)).toBeNull();
  });

  test("shows the error and offers a retry when the backend cannot be reached", async () => {
    const user = userEvent.setup();
    const routes = { [ANALYSIS_PATHS.snapshot]: BACKEND_UNREACHABLE_RESPONSE };
    stubBackend(routes);
    renderPanel();
    expect(await screen.findByText("無法取得多時間框架快照")).toBeTruthy();

    routes[ANALYSIS_PATHS.snapshot] = successResponse(SNAPSHOT);
    await user.click(screen.getByRole("button", { name: "重試" }));

    expect(await findRows()).toHaveLength(3);
  });

  test("asks for nothing while the symbols are still loading", () => {
    const fetchMock = stubBackend({});

    renderPanel({ kind: "loading" });

    expect(fetchMock).not.toHaveBeenCalled();
    expect(screen.queryByRole("table")).toBeNull();
  });

  test("says so when the symbols cannot be loaded", async () => {
    const user = userEvent.setup();
    const onRetrySymbols = vi.fn();
    stubBackend({});
    renderPanel({ kind: "error", error: BACKEND_UNREACHABLE, lastSuccessAt: null }, onRetrySymbols);

    await user.click(screen.getByRole("button", { name: "重試" }));

    expect(screen.getByText("無法取得標的清單")).toBeTruthy();
    expect(onRetrySymbols).toHaveBeenCalledOnce();
  });

  test("says so when the backend lists no symbols", () => {
    stubBackend({});

    renderPanel({ kind: "ready", data: [], refreshError: null });

    expect(screen.getByText("後端沒有任何標的，還沒有可以分析的對象。")).toBeTruthy();
  });
});
