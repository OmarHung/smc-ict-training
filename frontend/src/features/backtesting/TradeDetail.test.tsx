// @vitest-environment happy-dom
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test, vi } from "vitest";

import {
  AI_TRADES,
  EXPECTED_R_VARIANT,
  OUT_OF_SAMPLE_DETAIL,
  RAW_TRADE_DETAIL,
  RULE_DETAIL,
  tradePath,
  TRADES,
  UNKNOWN_VARIANT_RESPONSE,
} from "@/test/backtestFixtures";
import { renderWithProviders } from "@/test/renderWithProviders";
import {
  BACKEND_UNREACHABLE_RESPONSE,
  countRequests,
  stubBackend,
  successResponse,
  type StubResponse,
} from "@/test/stubBackend";
import type { BacktestTrade } from "@/types/backtest";

import { TradeDetail } from "./TradeDetail";

function tradeAt(trades: readonly BacktestTrade[], index: number): BacktestTrade {
  const trade = trades[index];
  if (trade === undefined) {
    throw new Error(`樣本沒有第 ${index + 1} 筆交易`);
  }
  return trade;
}

const TRADE = tradeAt(TRADES, 0);
const SCORED_TRADE = tradeAt(AI_TRADES, 1);
const DETAIL_PATH = tradePath(RULE_DETAIL.id, TRADE.sequence);
const DETAIL_ID = "backtest-trade-1";
const LOADING_NOTE = "正在讀取這筆交易的成交與 Setup…";

function stubDetail(response: StubResponse = successResponse(RAW_TRADE_DETAIL)) {
  const routes = { [DETAIL_PATH]: response };
  return { routes, fetchMock: stubBackend(routes) };
}

function renderDetail(trade: BacktestTrade = TRADE) {
  return renderWithProviders(
    <TradeDetail id={DETAIL_ID} jobId={RULE_DETAIL.id} trade={trade} variant="rule" />,
  );
}

/** 某一段（小標題底下）的「名稱 → 值」。 */
function factsOf(title: string): Record<string, string | null | undefined> {
  const section = screen.getByRole("heading", { name: title }).parentElement;
  if (section === null) {
    throw new Error(`找不到「${title}」這一段`);
  }
  return Object.fromEntries(
    within(section)
      .getAllByRole("term")
      .map((term) => [term.textContent, term.nextElementSibling?.textContent]),
  );
}

/** 成交表格每一列各儲存格的文字（不含表頭）。 */
function fillRows(): (string | null)[][] {
  return within(screen.getByRole("table", { name: "成交" }))
    .getAllByRole("row")
    .slice(1)
    .map((row) =>
      within(row)
        .getAllByRole("cell")
        .map((cell) => cell.textContent),
    );
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("TradeDetail", () => {
  test("splits the result of the trade into its costs straight from the row", () => {
    stubDetail();

    renderDetail();

    expect(factsOf("成本拆解 Costs")).toEqual({
      "損益（未扣成本）": "+161.43",
      手續費: "8.21",
      滑價與點差: "0.00",
      "資金費率（負值是收入）": "0.00",
      "淨損益（已扣成本）": "+153.22",
      "R（未扣成本）": "+2.00 R",
      "淨 R（已扣成本）": "+1.90 R",
    });
  });

  test("shows the plan, the size and the market context at entry before the fills arrive", () => {
    stubDetail();

    renderDetail();

    expect(screen.getByRole("status").textContent).toBe(LOADING_NOTE);
    expect(factsOf("計畫與部位 Plan")["起始風險（1 R）"]).toBe("80.75");
    expect(factsOf("進場當下的環境 Context")).toEqual({
      交易時段: "new_york_pm、silver_bullet_pm",
      趨勢: "多頭趨勢 Bull",
      波動: "高波動 High",
    });
    expect(screen.queryByRole("table", { name: "成交" })).toBeNull();
  });

  test("says a rule-only trade has no model scores", () => {
    stubDetail();

    renderDetail();

    expect(screen.getByText("這筆交易沒有記錄模型分數。")).toBeTruthy();
  });

  test("lists the score each model gave the trade at entry", () => {
    const path = tradePath(OUT_OF_SAMPLE_DETAIL.id, SCORED_TRADE.sequence, EXPECTED_R_VARIANT);
    const fetchMock = stubBackend({ [path]: successResponse(RAW_TRADE_DETAIL) });

    renderWithProviders(
      <TradeDetail
        id="backtest-trade-2"
        jobId={OUT_OF_SAMPLE_DETAIL.id}
        trade={SCORED_TRADE}
        variant={EXPECTED_R_VARIANT}
      />,
    );

    expect(factsOf("模型分數 Scores")).toEqual({ "expected-r-lgbm v4": "0.1499" });
    expect(countRequests(fetchMock, path)).toBe(1);
  });

  test("lists the notes of the trade only when it has some", () => {
    stubDetail();

    renderDetail({ ...TRADE, notes: ["資金費率的歷史資料不足，這一段以 0 計算"] });

    expect(screen.getByRole("heading", { name: "備註 Notes" })).toBeTruthy();
    expect(screen.getByRole("listitem").textContent).toBe(
      "資金費率的歷史資料不足，這一段以 0 計算",
    );
  });

  test("has no notes section for a trade without notes", () => {
    stubDetail();

    renderDetail();

    expect(screen.queryByRole("heading", { name: "備註 Notes" })).toBeNull();
  });

  test("asks the backend for the fills of this trade and lists every fill", async () => {
    const { fetchMock } = stubDetail();

    renderDetail();

    expect(await screen.findByRole("table", { name: "成交" })).toBeTruthy();
    expect(countRequests(fetchMock, DETAIL_PATH)).toBe(1);
    expect(
      within(screen.getByRole("table", { name: "成交" }))
        .getAllByRole("columnheader")
        .map((header) => header.textContent),
    ).toEqual(["種類", "時間", "成交價", "參考價", "口數", "手續費", "吃單 / 掛單", "備註"]);
    expect(fillRows()).toEqual([
      ["進場 Entry", "2026-01-15 19:20 UTC", "3,287.51", "3,287.51", "62.16", "4.09", "掛單 Maker", "—"],
      ["停利 Take profit", "2026-01-15 22:35 UTC", "3,313.48", "3,313.48", "62.16", "4.12", "掛單 Maker", "—"],
    ]);
    expect(screen.queryByText(LOADING_NOTE)).toBeNull();
  });

  test("marks a taker fill, and shows a dash for a fill without a reference price", async () => {
    const [entry] = RAW_TRADE_DETAIL.fills;
    stubDetail(
      successResponse({
        ...RAW_TRADE_DETAIL,
        fills: [{ ...entry, is_taker: true, reference_price: null, note: "市價進場" }],
      }),
    );

    renderDetail();

    await screen.findByRole("table", { name: "成交" });
    expect(fillRows()[0]?.slice(3)).toEqual(["—", "62.16", "4.09", "吃單 Taker", "市價進場"]);
  });

  test("says so when the backend reported no fills", async () => {
    stubDetail(successResponse({ ...RAW_TRADE_DETAIL, fills: [] }));

    renderDetail();

    expect(await screen.findByText("後端沒有回報這筆交易的任何成交。")).toBeTruthy();
    expect(screen.queryByRole("table", { name: "成交" })).toBeNull();
  });

  test("shows the setup the trade was taken on, its conditions and its evidence", async () => {
    stubDetail();

    renderDetail();

    await screen.findByRole("heading", { name: "進場當下的 Setup 依據" });
    const setup = factsOf("進場當下的 Setup 依據");
    expect(setup["狀態"]).toBe("valid");
    expect(setup["進場區間"]).toBe("3,287.49 ～ 3,287.51");
    expect(setup["成立的選配條件"]).toBe("favourable_price_zone、after_sweep");
    expect(setup["命中的排除條件"]).toBe("無");
    const conditions = factsOf("條件 Conditions");
    expect(conditions.risk_reward_ok).toBe("成立");
    expect(conditions.stop_too_wide).toBe("不成立");
    expect(factsOf("成立的依據 Evidence").target_source).toBe("risk_multiple");
  });

  test("says the setup recorded no conditions or evidence instead of leaving the sections blank", async () => {
    stubDetail(
      successResponse({
        ...RAW_TRADE_DETAIL,
        setup: { ...RAW_TRADE_DETAIL.setup, conditions: null, evidence: null },
      }),
    );

    renderDetail();

    expect(await screen.findByText("沒有記錄任何條件。")).toBeTruthy();
    expect(screen.getByText("沒有記錄成立的依據。")).toBeTruthy();
  });

  test("says the backend kept no setup for the trade", async () => {
    stubDetail(successResponse({ ...RAW_TRADE_DETAIL, setup: null }));

    renderDetail();

    expect(
      await screen.findByText("後端沒有記錄這筆交易進場當下的 Setup 依據。"),
    ).toBeTruthy();
    expect(screen.queryByRole("heading", { name: "條件 Conditions" })).toBeNull();
    expect(screen.getByRole("table", { name: "成交" })).toBeTruthy();
  });

  test("reports the backend error for the fills while keeping the cost split", async () => {
    stubDetail(UNKNOWN_VARIANT_RESPONSE);

    renderDetail();

    expect(await screen.findByText("無法取得這筆交易的成交與 Setup")).toBeTruthy();
    expect(screen.getByText("NOT_FOUND · HTTP 404")).toBeTruthy();
    expect(factsOf("成本拆解 Costs")["淨損益（已扣成本）"]).toBe("+153.22");
    expect(screen.queryByRole("table", { name: "成交" })).toBeNull();
  });

  test("shows the fills after a retry succeeds", async () => {
    const user = userEvent.setup();
    const { routes, fetchMock } = stubDetail(BACKEND_UNREACHABLE_RESPONSE);
    renderDetail();
    await screen.findByText("無法取得這筆交易的成交與 Setup");
    routes[DETAIL_PATH] = successResponse(RAW_TRADE_DETAIL);

    await user.click(screen.getByRole("button", { name: "重試" }));

    expect(await screen.findByRole("table", { name: "成交" })).toBeTruthy();
    expect(countRequests(fetchMock, DETAIL_PATH)).toBe(2);
  });

  test("carries the id the expand button points at", () => {
    stubDetail();

    renderDetail();

    expect(document.getElementById(DETAIL_ID)?.textContent).toContain("成本拆解 Costs");
  });
});
