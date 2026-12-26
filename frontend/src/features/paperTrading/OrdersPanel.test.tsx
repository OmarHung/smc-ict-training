// @vitest-environment happy-dom
import { screen, within } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";

import {
  FIRST_PAGE,
  ORDERS_META,
  pageResponse,
  paperLedgerPath,
  RAW_ORDERS,
  RUNNING_ID,
} from "@/test/paperFixtures";
import { renderWithProviders } from "@/test/renderWithProviders";
import {
  BACKEND_UNREACHABLE_RESPONSE,
  countRequests,
  stubBackend,
  type StubResponse,
} from "@/test/stubBackend";

import { OrdersPanel } from "./OrdersPanel";

const PATH = paperLedgerPath("orders", RUNNING_ID, FIRST_PAGE);
const PAGE_TEXT = "第 1–3 筆，共 3 筆";

function renderPanel(response: StubResponse = pageResponse(RAW_ORDERS, ORDERS_META)) {
  const fetchMock = stubBackend({ [PATH]: response });
  renderWithProviders(<OrdersPanel pollInterval={false} sessionId={RUNNING_ID} />);
  return fetchMock;
}

function table(): HTMLElement {
  return screen.getByRole("group", { name: "進場單" });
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
  vi.unstubAllGlobals();
});

describe("OrdersPanel", () => {
  test("asks for the first page of this account's entry orders", () => {
    const fetchMock = renderPanel();

    expect(countRequests(fetchMock, PATH)).toBe(1);
    expect(screen.getByRole("region", { name: "進場單 Orders" }).getAttribute("aria-busy")).toBe(
      "true",
    );
  });

  test("lists when each order was sent, its prices, its deadline and how it ended", async () => {
    renderPanel();
    await screen.findByText(PAGE_TEXT);

    expect(
      within(table())
        .getAllByRole("columnheader")
        .map((header) => header.textContent),
    ).toEqual([
      "送出時間",
      "標的",
      "方向",
      "種類",
      "價格",
      "停損",
      "停利",
      "口數",
      "風險金額",
      "期限",
      "狀態",
      "結束時間",
    ]);
    expect(rows()).toEqual([
      [
        "2026-12-26 04:50 UTC",
        "BTC-USDT-SWAP",
        "做空 Short",
        "限價單 Limit",
        "98,450.5",
        "98,950",
        "97,450",
        "0.03",
        "40.20",
        "2026-12-26 06:00 UTC",
        "等待成交",
        "—",
      ],
      [
        "2026-12-26 03:40 UTC",
        "ETH-USDT-SWAP",
        "做多 Long",
        "限價單 Limit",
        "3,301.2",
        "3,276",
        "3,351.6",
        "3.2",
        "80.64",
        "2026-12-26 04:40 UTC",
        "成交",
        "2026-12-26 03:45 UTC",
      ],
      [
        "2026-12-10 07:30 UTC",
        "BTC-USDT-SWAP",
        "做空 Short",
        "限價單 Limit",
        "98,450.5",
        "98,950",
        "97,450",
        "0.03",
        "40.20",
        "2026-12-10 08:30 UTC",
        "模擬交易停止時取消",
        "2026-12-10 08:00 UTC",
      ],
    ]);
  });

  test("states that these orders are simulated and never reach an exchange", () => {
    renderPanel();

    expect(
      screen.getByText("模擬的進場單，沒有送到任何交易所；到期限還沒成交就取消。"),
    ).toBeTruthy();
  });

  test("says there are no orders yet when the account has none", async () => {
    renderPanel(pageResponse([], { total: 0, limit: 25, offset: 0 }));

    expect(await screen.findByText("這個帳戶還沒有任何進場單。")).toBeTruthy();
    expect(screen.getByText("共 0 筆")).toBeTruthy();
  });

  test("shows the error when the orders cannot be loaded", async () => {
    renderPanel(BACKEND_UNREACHABLE_RESPONSE);

    expect(await screen.findByText("無法取得進場單")).toBeTruthy();
    expect(screen.queryByRole("group", { name: "進場單" })).toBeNull();
  });
});
