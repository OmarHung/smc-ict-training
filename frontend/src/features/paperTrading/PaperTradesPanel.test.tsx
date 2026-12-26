// @vitest-environment happy-dom
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test, vi } from "vitest";

import {
  FIRST_PAGE,
  pageResponse,
  PAPER_TRADES_META,
  paperLedgerPath,
  RAW_PAPER_TRADE_DETAIL,
  RAW_PAPER_TRADES,
  RUNNING_ID,
} from "@/test/paperFixtures";
import { renderWithProviders } from "@/test/renderWithProviders";
import {
  BACKEND_UNREACHABLE_RESPONSE,
  countRequests,
  stubBackend,
  successResponse,
  type StubResponse,
} from "@/test/stubBackend";

import { PaperTradesPanel } from "./PaperTradesPanel";

const PATH = paperLedgerPath("trades", RUNNING_ID, FIRST_PAGE);
const DETAIL_PATH = paperLedgerPath("trades/1");
const PAGE_TEXT = "第 1–3 筆，共 3 筆";

function renderPanel(routes: Record<string, StubResponse> = {}) {
  const fetchMock = stubBackend({
    [PATH]: pageResponse(RAW_PAPER_TRADES, PAPER_TRADES_META),
    [DETAIL_PATH]: successResponse(RAW_PAPER_TRADE_DETAIL),
    ...routes,
  });
  renderWithProviders(<PaperTradesPanel pollInterval={false} sessionId={RUNNING_ID} />);
  return fetchMock;
}

function table(): HTMLElement {
  return screen.getByRole("group", { name: "已出場的交易" });
}

/** 主列（有「展開 / 收合」按鈕的列）。 */
function mainRows(): HTMLElement[] {
  return within(table())
    .getAllByRole("row")
    .filter((row) => within(row).queryByRole("button", { name: /^(展開|收合)第 \d+ 筆交易$/ }) !== null);
}

function rows(): (string | null)[][] {
  return mainRows().map((row) =>
    within(row)
      .getAllByRole("cell")
      .map((cell) => cell.textContent),
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("PaperTradesPanel", () => {
  test("asks for the first page of this account's closed trades", () => {
    const fetchMock = renderPanel();

    expect(countRequests(fetchMock, PATH)).toBe(1);
    expect(countRequests(fetchMock, DETAIL_PATH)).toBe(0);
    expect(
      screen.getByRole("region", { name: "已出場的交易 Closed Positions" }).getAttribute("aria-busy"),
    ).toBe("true");
  });

  test("lists what each trade was, when it was open and how it ended, net of costs", async () => {
    renderPanel();
    await screen.findByText(PAGE_TEXT);

    expect(
      within(table())
        .getAllByRole("columnheader")
        .map((header) => header.textContent),
    ).toEqual([
      "#",
      "出場時間",
      "進場時間",
      "標的",
      "定義",
      "方向",
      "進場價",
      "出場價",
      "淨損益",
      "淨 R",
      "成本",
      "出場原因",
      "明細",
    ]);
    expect(rows()).toEqual([
      [
        "1",
        "2026-01-15 22:35 UTC",
        "2026-01-15 19:20 UTC",
        "ETH-USDT-SWAP5m",
        "silver_bullet_5m",
        "做多 Long",
        "3,287.51",
        "3,313.48",
        "+153.22",
        "+1.90 R",
        "8.21",
        "停利 Take profit",
        "展開",
      ],
      [
        "2",
        "2026-01-16 15:20 UTC",
        "2026-01-16 15:20 UTC",
        "ETH-USDT-SWAP5m",
        "silver_bullet_5m",
        "做多 Long",
        "3,302.24",
        "3,283.6288875",
        "-101.43",
        "-1.18 R",
        "15.15",
        "停損 Stop loss",
        "展開",
      ],
      [
        "3",
        "2026-01-16 15:35 UTC",
        "2026-01-15 14:50 UTC",
        "BTC-USDT-SWAP1H",
        "ote_entry_1h",
        "做多 Long",
        "95,602.1",
        "94,537.659675",
        "-99.97",
        "-1.09 R",
        "7.96",
        "停損 Stop loss",
        "展開",
      ],
    ]);
  });

  test("names a trade that was closed because the account was stopped", async () => {
    const forced = { ...RAW_PAPER_TRADES[0], exit_reason: "session_end" };
    renderPanel({ [PATH]: pageResponse([forced], { total: 1, limit: 25, offset: 0 }) });
    await screen.findByText("第 1–1 筆，共 1 筆");

    expect(rows()[0]?.[11]).toBe("模擬交易停止時平倉 Session end");
  });

  test("states that the figures are after trading costs, even before the trades arrive", () => {
    renderPanel();

    expect(screen.getByRole("note").textContent).toBe(
      "以下績效皆已扣除交易成本（手續費、滑價與點差、資金費率）。",
    );
    expect(
      screen.getByText(/「淨損益」與「淨 R」已經扣掉這筆交易的手續費、滑價與點差、資金費率/)
        .textContent,
    ).toContain("進場當下的 Setup 與每一項檢查");
  });

  test("says the newest exit comes first", () => {
    renderPanel();

    expect(
      screen.getByText(/「淨損益」與「淨 R」已經扣掉這筆交易的手續費、滑價與點差、資金費率/)
        .textContent,
    ).toContain("最新出場的交易排在最前面。");
    expect(screen.queryByText(/依出場的先後排列/)).toBeNull();
  });

  test("keeps the order the backend returned, newest exit first, without sorting", async () => {
    const newestFirst = [...RAW_PAPER_TRADES].reverse();
    renderPanel({ [PATH]: pageResponse(newestFirst, PAPER_TRADES_META) });
    await screen.findByText(PAGE_TEXT);

    expect(rows().map((cells) => cells[0])).toEqual(["3", "2", "1"]);
  });

  test("names each row's toggle after its trade while showing the same short text", async () => {
    renderPanel();
    await screen.findByText(PAGE_TEXT);

    const toggles = within(table()).getAllByRole("button", { name: /^展開第 \d+ 筆交易$/ });

    expect(toggles.map((toggle) => toggle.getAttribute("aria-label"))).toEqual([
      "展開第 1 筆交易",
      "展開第 2 筆交易",
      "展開第 3 筆交易",
    ]);
    expect(toggles.map((toggle) => toggle.textContent)).toEqual(["展開", "展開", "展開"]);
  });

  test("opens a trade to show its costs, fills and the decision behind it", async () => {
    const user = userEvent.setup();
    const fetchMock = renderPanel();
    await screen.findByText(PAGE_TEXT);

    await user.click(within(mainRows()[0]!).getByRole("button", { name: "展開第 1 筆交易" }));

    expect(await screen.findByRole("heading", { name: "成交 Fills" })).toBeTruthy();
    expect(screen.getByRole("heading", { name: "成本拆解 Costs" })).toBeTruthy();
    expect(screen.getByRole("heading", { name: "決策的每一項檢查 Checks" })).toBeTruthy();
    expect(countRequests(fetchMock, DETAIL_PATH)).toBe(1);
    const button = within(mainRows()[0]!).getByRole("button", { name: "收合第 1 筆交易" });
    expect(button.getAttribute("aria-expanded")).toBe("true");
    expect(document.getElementById(button.getAttribute("aria-controls") ?? "")).not.toBeNull();
  });

  test("closes the trade again", async () => {
    const user = userEvent.setup();
    renderPanel();
    await screen.findByText(PAGE_TEXT);
    await user.click(within(mainRows()[0]!).getByRole("button", { name: "展開第 1 筆交易" }));
    await screen.findByRole("heading", { name: "成交 Fills" });

    await user.click(within(mainRows()[0]!).getByRole("button", { name: "收合第 1 筆交易" }));

    expect(screen.queryByRole("heading", { name: "成本拆解 Costs" })).toBeNull();
    expect(rows()[0]?.[12]).toBe("展開");
  });

  test("says there are no closed trades yet when the account has none", async () => {
    renderPanel({ [PATH]: pageResponse([], { total: 0, limit: 25, offset: 0 }) });

    expect(await screen.findByText("這個帳戶還沒有任何已經出場的交易。")).toBeTruthy();
  });

  test("shows the error when the trades cannot be loaded", async () => {
    renderPanel({ [PATH]: BACKEND_UNREACHABLE_RESPONSE });

    expect(await screen.findByText("無法取得已出場的交易")).toBeTruthy();
    expect(screen.queryByRole("group", { name: "已出場的交易" })).toBeNull();
  });
});
