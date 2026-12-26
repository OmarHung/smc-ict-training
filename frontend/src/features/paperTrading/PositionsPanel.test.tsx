// @vitest-environment happy-dom
import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test, vi } from "vitest";

import type { PaperPollInterval } from "@/hooks/usePaperTrading";
import { paperLedgerPath, RAW_POSITION, RUNNING_ID } from "@/test/paperFixtures";
import { renderWithProviders } from "@/test/renderWithProviders";
import {
  BACKEND_UNREACHABLE_RESPONSE,
  countRequests,
  stubBackend,
  successResponse,
  type StubResponse,
} from "@/test/stubBackend";

import { PositionsPanel } from "./PositionsPanel";

const PATH = paperLedgerPath("positions");
const POLL_MS = 30_000;

function renderPanel(response: StubResponse, pollInterval: PaperPollInterval = false) {
  const routes = { [PATH]: response };
  const fetchMock = stubBackend(routes);
  renderWithProviders(<PositionsPanel pollInterval={pollInterval} sessionId={RUNNING_ID} />);
  return { routes, fetchMock };
}

function card(): HTMLElement {
  return screen.getByRole("region", { name: "還持有的部位 Open Positions" });
}

function table(): HTMLElement {
  return screen.getByRole("group", { name: "還持有的部位" });
}

/** 表格上方的說明，依畫面上的順序。 */
function notes(): (string | null)[] {
  return within(screen.getByRole("list", { name: "部位表的說明" }))
    .getAllByRole("listitem")
    .map((item) => item.textContent);
}

function headers(): (string | null)[] {
  return within(table())
    .getAllByRole("columnheader")
    .map((header) => header.textContent);
}

function rows(): (string | null)[][] {
  return within(table())
    .getAllByRole("row")
    .map((row) =>
      within(row)
        .queryAllByRole("cell")
        .map((cell) => cell.textContent),
    )
    .filter((cells) => cells.length > 0);
}

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("PositionsPanel", () => {
  test("asks for the positions of this account and shows no values while loading", () => {
    const { fetchMock } = renderPanel(successResponse([RAW_POSITION]));

    expect(countRequests(fetchMock, PATH)).toBe(1);
    expect(card().getAttribute("aria-busy")).toBe("true");
    expect(screen.queryAllByRole("cell")).toEqual([]);
  });

  test("lists each open position with its current and initial size and stop", async () => {
    renderPanel(successResponse([RAW_POSITION]));
    await screen.findByText("1 個");

    expect(headers()).toEqual([
      "標的",
      "定義",
      "方向",
      "進場時間",
      "進場價",
      "口數",
      "停損",
      "停利",
      "標記價",
      "未實現損益",
      "手續費",
      "資金費率",
      "持有期限",
    ]);
    expect(rows()).toEqual([
      [
        "ETH-USDT-SWAP5m",
        "silver_bullet_5m",
        "做多 Long",
        "2026-12-26 03:45 UTC",
        "3,301.2",
        "1.6一開始 3.2",
        "3,301.2一開始 3,276",
        "3,351.6",
        "3,331.05",
        "+47.75",
        "2.11",
        "-0.42",
        "2026-12-27 03:45 UTC",
      ],
    ]);
  });

  test("says the mark price is the last closed candle, not a live quote", async () => {
    renderPanel(successResponse([RAW_POSITION]));
    await screen.findByText("1 個");

    expect(notes()[0]).toBe("標記價是 as_of 那一根 K 線的收盤價，不是即時報價。");
  });

  test("says the unrealized figure is the price difference only, with fees and funding listed apart", async () => {
    renderPanel(successResponse([RAW_POSITION]));
    await screen.findByText("1 個");

    expect(notes()[1]).toBe(
      "未實現損益只算價差（標記價與進場價的差 × 口數 × 合約大小）；這個部位已經付的手續費與資金費率不在裡面，它們已經從餘額扣除，列在同一列的欄位裡。",
    );
    expect(card().textContent).not.toContain("已扣除到目前為止的手續費與資金費率");
  });

  test("says which sign of the funding column is paid and which is received", async () => {
    renderPanel(successResponse([RAW_POSITION]));
    await screen.findByText("1 個");

    expect(notes()[2]).toBe("「資金費率」是淨支出：正值是付出，負值是收到。");
  });

  test("shows dashes for what the backend has not worked out yet", async () => {
    renderPanel(
      successResponse([
        { ...RAW_POSITION, mark_price: null, unrealized_pnl: null, holding_deadline: null },
      ]),
    );
    await screen.findByText("1 個");

    const [cells] = rows();
    expect(cells?.[8]).toBe("—");
    expect(cells?.[9]).toBe("—");
    expect(cells?.[12]).toBe("—");
  });

  test("does not colour the unrealized profit or loss", async () => {
    renderPanel(successResponse([RAW_POSITION]));
    await screen.findByText("1 個");

    expect(card().querySelector(".text-positive-ink, .text-negative")).toBeNull();
  });

  test("says the account holds nothing when there are no positions", async () => {
    renderPanel(successResponse([]));

    expect(await screen.findByText("目前沒有持有任何部位。")).toBeTruthy();
    expect(screen.getByText("0 個")).toBeTruthy();
  });

  test("shows the error and retries when the positions cannot be loaded", async () => {
    const user = userEvent.setup();
    const { routes } = renderPanel(BACKEND_UNREACHABLE_RESPONSE);
    expect(await screen.findByText("無法取得還持有的部位")).toBeTruthy();

    routes[PATH] = successResponse([RAW_POSITION]);
    await user.click(screen.getByRole("button", { name: "重試" }));

    expect(await screen.findByText("1 個")).toBeTruthy();
  });

  test("refreshes while the account is in progress", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const { routes, fetchMock } = renderPanel(successResponse([RAW_POSITION]), POLL_MS);
    await screen.findByText("1 個");

    routes[PATH] = successResponse([]);
    await act(() => vi.advanceTimersByTimeAsync(POLL_MS));

    expect(await screen.findByText("目前沒有持有任何部位。")).toBeTruthy();
    expect(countRequests(fetchMock, PATH)).toBe(2);
  });

  test("does not refresh an account that has ended", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const { fetchMock } = renderPanel(successResponse([RAW_POSITION]), false);
    await screen.findByText("1 個");

    await act(() => vi.advanceTimersByTimeAsync(POLL_MS * 3));

    await waitFor(() => expect(countRequests(fetchMock, PATH)).toBe(1));
  });
});
