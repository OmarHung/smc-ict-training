// @vitest-environment happy-dom
import { screen, within } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";

import {
  FIRST_PAGE,
  pageResponse,
  paperLedgerPath,
  RAW_TRANSACTIONS,
  RUNNING_ID,
  TRANSACTIONS_META,
} from "@/test/paperFixtures";
import { renderWithProviders } from "@/test/renderWithProviders";
import {
  BACKEND_UNREACHABLE_RESPONSE,
  countRequests,
  stubBackend,
  type StubResponse,
} from "@/test/stubBackend";

import { TransactionsPanel } from "./TransactionsPanel";

const PATH = paperLedgerPath("transactions", RUNNING_ID, FIRST_PAGE);
const PAGE_TEXT = "第 1–3 筆，共 3 筆";

function renderPanel(response: StubResponse = pageResponse(RAW_TRANSACTIONS, TRANSACTIONS_META)) {
  const fetchMock = stubBackend({ [PATH]: response });
  renderWithProviders(<TransactionsPanel pollInterval={false} sessionId={RUNNING_ID} />);
  return fetchMock;
}

function table(): HTMLElement {
  return screen.getByRole("group", { name: "交易明細" });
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

describe("TransactionsPanel", () => {
  test("asks for the first page of this account's transactions", () => {
    const fetchMock = renderPanel();

    expect(countRequests(fetchMock, PATH)).toBe(1);
    expect(
      screen.getByRole("region", { name: "交易明細 Transactions" }).getAttribute("aria-busy"),
    ).toBe("true");
  });

  test("lists every fill and funding settlement with what it did to the balance", async () => {
    renderPanel();
    await screen.findByText(PAGE_TEXT);

    expect(
      within(table())
        .getAllByRole("columnheader")
        .map((header) => header.textContent),
    ).toEqual([
      "#",
      "時間",
      "種類",
      "標的",
      "口數",
      "價格",
      "參考價",
      "吃單 / 掛單",
      "手續費",
      "資金費率",
      "餘額變動",
      "備註",
    ]);
    expect(rows()).toEqual([
      [
        "3",
        "2026-12-26 04:00 UTC",
        "資金費率結算 Funding",
        "ETH-USDT-SWAP",
        "—",
        "3,320.4",
        "—",
        "—",
        "0.00",
        "-0.008%",
        "+0.42",
        "—",
      ],
      [
        "2",
        "2026-12-26 03:55 UTC",
        "分批停利 Partial target",
        "ETH-USDT-SWAP",
        "1.6",
        "3,326.4",
        "3,326.4",
        "掛單 Maker",
        "1.06",
        "—",
        "+39.26",
        "第一個目標",
      ],
      [
        "1",
        "2026-12-26 03:45 UTC",
        "進場 Entry",
        "ETH-USDT-SWAP",
        "3.2",
        "3,301.2",
        "3,301.2",
        "吃單 Taker",
        "1.05",
        "—",
        "-1.05",
        "—",
      ],
    ]);
  });

  test("names the forced close when the account was stopped", async () => {
    const forced = { ...RAW_TRANSACTIONS[2], sequence: 9, kind: "session_end" };
    renderPanel(pageResponse([forced], { total: 1, limit: 25, offset: 0 }));
    await screen.findByText("第 1–1 筆，共 1 筆");

    expect(rows()[0]?.[2]).toBe("模擬交易停止時平倉 Session end");
  });

  test("states that every row is simulated and what the prices include", () => {
    renderPanel();

    expect(
      screen.getByText(/每一筆都是模擬的成交或資金費率結算。價格已經包含滑價與點差/),
    ).toBeTruthy();
  });

  test("says there is nothing yet when the account has no transactions", async () => {
    renderPanel(pageResponse([], { total: 0, limit: 25, offset: 0 }));

    expect(await screen.findByText("這個帳戶還沒有任何成交或資金費率結算。")).toBeTruthy();
  });

  test("shows the error when the transactions cannot be loaded", async () => {
    renderPanel(BACKEND_UNREACHABLE_RESPONSE);

    expect(await screen.findByText("無法取得交易明細")).toBeTruthy();
    expect(screen.queryByRole("group", { name: "交易明細" })).toBeNull();
  });
});
