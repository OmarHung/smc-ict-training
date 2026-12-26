// @vitest-environment happy-dom
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test, vi } from "vitest";

import {
  PAPER_NOT_FOUND_RESPONSE,
  PAPER_TRADES,
  paperLedgerPath,
  RAW_PAPER_TRADE_DETAIL,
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
import type { PaperTrade } from "@/types/paperTrading";

import { PaperTradeDetail } from "./PaperTradeDetail";

const TRADE = PAPER_TRADES[0]!;
const PATH = paperLedgerPath("trades/1");
const DETAIL_ID = "paper-trade-detail-1";

function renderDetail(
  response: StubResponse = successResponse(RAW_PAPER_TRADE_DETAIL),
  trade: PaperTrade = TRADE,
) {
  const routes = { [PATH]: response };
  const fetchMock = stubBackend(routes);
  const view = renderWithProviders(
    <PaperTradeDetail id={DETAIL_ID} sessionId={RUNNING_ID} trade={trade} />,
  );
  return { routes, fetchMock, ...view };
}

function facts(): Record<string, string | null | undefined> {
  return Object.fromEntries(
    screen.getAllByRole("term").map((term) => [term.textContent, term.nextElementSibling?.textContent]),
  );
}

function headings(): (string | null)[] {
  return screen.getAllByRole("heading", { level: 4 }).map((heading) => heading.textContent);
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("PaperTradeDetail", () => {
  test("shows what the row already knows straight away, while the rest is loading", () => {
    const { fetchMock, container } = renderDetail();

    expect(container.querySelector(`#${DETAIL_ID}`)).not.toBeNull();
    expect(headings()).toEqual([
      "成本拆解 Costs",
      "計畫與部位 Plan",
      "進場當下的環境 Context",
      "模型分數 Scores",
    ]);
    expect(screen.getByRole("status").textContent).toBe("正在讀取這筆交易的成交與 Setup…");
    expect(countRequests(fetchMock, PATH)).toBe(1);
  });

  test("breaks the result down into price profit, each cost and the net", () => {
    renderDetail();

    expect(facts()).toMatchObject({
      "損益（未扣成本）": "+161.43",
      手續費: "8.21",
      滑價與點差: "0.00",
      "淨損益（已扣成本）": "+153.22",
      "R（未扣成本）": "+2.00 R",
      "淨 R（已扣成本）": "+1.90 R",
    });
  });

  test("shows the size the trade was opened with and the stop it was entered with", () => {
    renderDetail(undefined, { ...TRADE, initial_stop_loss: 3270 });

    expect(TRADE.contracts).toBe(0);
    expect(facts()).toMatchObject({
      口數: "62.16",
      進場時的停損: "3,270",
      "起始風險（1 R）": "80.75",
    });
    expect(Object.keys(facts())).not.toContain("最後的停損");
  });

  test("says which sign of the funding is income", () => {
    renderDetail();

    expect(Object.keys(facts())).toContain("資金費率（負值是收入）");
  });

  test("says so when the trade has no model scores", () => {
    renderDetail();

    expect(screen.getByText("這筆交易沒有記錄模型分數。")).toBeTruthy();
  });

  test("lists the notes recorded on the trade", () => {
    renderDetail(undefined, { ...TRADE, notes: ["第一個目標成交之後停損移到進場價"] });

    const notes = screen.getByRole("heading", { name: "備註 Notes" }).parentElement!;
    expect(within(notes).getAllByRole("listitem").map((item) => item.textContent)).toEqual([
      "第一個目標成交之後停損移到進場價",
    ]);
  });

  test("leaves the notes out when there are none", () => {
    renderDetail();

    expect(screen.queryByRole("heading", { name: "備註 Notes" })).toBeNull();
  });

  test("adds every fill once the backend has answered", async () => {
    renderDetail();

    const fills = (await screen.findByRole("heading", { name: "成交 Fills" })).parentElement!;
    const rows = within(fills)
      .getAllByRole("row")
      .map((row) =>
        within(row)
          .queryAllByRole("cell")
          .map((cell) => cell.textContent),
      )
      .filter((cells) => cells.length > 0);
    expect(rows).toEqual([
      ["進場 Entry", "2026-01-15 19:20 UTC", "3,287.51", "3,287.51", "62.16", "4.09", "掛單 Maker", "—"],
      [
        "停利 Take profit",
        "2026-01-15 22:35 UTC",
        "3,313.48",
        "3,313.48",
        "62.16",
        "4.12",
        "掛單 Maker",
        "—",
      ],
    ]);
    expect(screen.queryByRole("status")).toBeNull();
  });

  test("names the close that happened because the account was stopped", async () => {
    const [entry, exit] = RAW_PAPER_TRADE_DETAIL.fills;
    renderDetail(
      successResponse({ ...RAW_PAPER_TRADE_DETAIL, fills: [entry, { ...exit, kind: "session_end" }] }),
    );

    expect(await screen.findByText("模擬交易停止時平倉 Session end")).toBeTruthy();
  });

  test("adds the decision and every check behind the entry", async () => {
    renderDetail();

    expect(await screen.findByRole("heading", { name: "決策 Decision" })).toBeTruthy();
    expect(
      within(screen.getByRole("list", { name: "決策的檢查" }))
        .getAllByRole("listitem")
        .map((item) => item.textContent),
    ).toEqual(["通過規則引擎的判定規則引擎判定 Setup 成立", "通過風險報酬比風險報酬比 2.00 ≥ 1.50"]);
    expect(screen.getByRole("heading", { name: "進場當下的 Setup 依據" })).toBeTruthy();
  });

  test("says so when the backend recorded no decision for the trade", async () => {
    renderDetail(successResponse({ ...RAW_PAPER_TRADE_DETAIL, signal: null }));

    expect(
      await screen.findByText("後端沒有記錄這筆交易進場當下的 Setup 與決策。"),
    ).toBeTruthy();
    expect(screen.queryByRole("heading", { name: "決策 Decision" })).toBeNull();
  });

  test("shows the error for that part only and keeps the rest", async () => {
    renderDetail(PAPER_NOT_FOUND_RESPONSE);

    expect(await screen.findByText("無法取得這筆交易的成交與 Setup")).toBeTruthy();
    expect(screen.getByText("NOT_FOUND · HTTP 404")).toBeTruthy();
    expect(facts()["淨損益（已扣成本）"]).toBe("+153.22");
  });

  test("retries the part that failed", async () => {
    const user = userEvent.setup();
    const { routes } = renderDetail(BACKEND_UNREACHABLE_RESPONSE);
    await screen.findByText("無法取得這筆交易的成交與 Setup");

    routes[PATH] = successResponse(RAW_PAPER_TRADE_DETAIL);
    await user.click(screen.getByRole("button", { name: "重試" }));

    expect(await screen.findByRole("heading", { name: "成交 Fills" })).toBeTruthy();
    expect(screen.queryByText("無法取得這筆交易的成交與 Setup")).toBeNull();
  });
});
