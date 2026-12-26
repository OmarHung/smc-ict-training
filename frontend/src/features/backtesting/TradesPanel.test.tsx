// @vitest-environment happy-dom
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test, vi } from "vitest";

import {
  EXPECTED_R_VARIANT,
  IN_SAMPLE_DETAIL,
  IN_SAMPLE_RESULT,
  LR_VARIANT,
  NO_TRADES_RESULT,
  NOT_READY_RESPONSE,
  OUT_OF_SAMPLE_DETAIL,
  OUT_OF_SAMPLE_RESULT,
  RAW_AI_TRADES_PAGE,
  RAW_TRADE_DETAIL,
  RAW_TRADES_PAGE,
  resultOf,
  RULE_DETAIL,
  RULE_RESULT,
  tradePath,
  tradesPath,
  tradesResponse,
} from "@/test/backtestFixtures";
import { createQueryTestContext, renderWithProviders } from "@/test/renderWithProviders";
import {
  BACKEND_UNREACHABLE_RESPONSE,
  countRequests,
  stubBackend,
  successResponse,
  type StubResponse,
} from "@/test/stubBackend";
import type { BacktestDetail, BacktestResult } from "@/types/backtest";

import { TradesPanel } from "./TradesPanel";

const RULE_ID = RULE_DETAIL.id;
const FIRST_PAGE = tradesPath(RULE_ID);
const SECOND_PAGE = tradesPath(RULE_ID, "variant=rule&limit=25&offset=25");
const AI_QUERY = `variant=${encodeURIComponent(EXPECTED_R_VARIANT)}&limit=25&offset=0`;
const COST_NOTE = "以下績效皆已扣除交易成本（手續費、滑價與點差、資金費率）。";
const FIRST_PAGE_TEXT = "第 1–3 筆，共 130 筆";
/** 展開 / 收合按鈕的可及名稱帶著是第幾筆交易。 */
const EXPAND = /^展開第 \d+ 筆交易$/;
const COLLAPSE = /^收合第 \d+ 筆交易$/;

const [WINNING_TRADE, , BTC_TRADE] = RAW_TRADES_PAGE.data;

/** 後端的樣本一頁只有 3 筆；這裡的 `meta` 換成畫面實際要求的一頁 25 筆。 */
function pageOf(data: readonly unknown[], total: number, offset = 0): StubResponse {
  return tradesResponse({ data, meta: { total, limit: 25, offset } });
}

const RULE_PAGE = pageOf(RAW_TRADES_PAGE.data, 130);

/** 篩選之後的第一頁在後端的路徑。 */
function filteredPath(filter: string): string {
  return tradesPath(RULE_ID, `variant=rule&limit=25&offset=0&${filter}`);
}

function renderPanel(
  routes: Record<string, StubResponse>,
  job: BacktestDetail = RULE_DETAIL,
  result: BacktestResult = RULE_RESULT,
) {
  const fetchMock = stubBackend(routes);
  renderWithProviders(<TradesPanel job={job} result={result} />);
  return fetchMock;
}

function table(): HTMLElement {
  return screen.getByRole("group", { name: "交易明細" });
}

function headers(): (string | null)[] {
  return within(table())
    .getAllByRole("columnheader")
    .map((header) => header.textContent);
}

/** 主列（有「展開 / 收合」按鈕的列）。 */
function mainRows(): HTMLElement[] {
  return within(table())
    .getAllByRole("row")
    .filter((row) => within(row).queryByRole("button", { name: /展開|收合/ }) !== null);
}

function rows(): (string | null)[][] {
  return mainRows().map((row) =>
    within(row)
      .getAllByRole("cell")
      .map((cell) => cell.textContent),
  );
}

function selectValue(label: string): string {
  return screen.getByLabelText<HTMLSelectElement>(label).value;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("TradesPanel", () => {
  test("asks for the first page of the strategy and shows no values while it loads", () => {
    const fetchMock = renderPanel({ [FIRST_PAGE]: RULE_PAGE });

    expect(countRequests(fetchMock, FIRST_PAGE)).toBe(1);
    expect(screen.getByRole("region", { name: "交易明細 Trades" }).getAttribute("aria-busy")).toBe(
      "true",
    );
    expect(screen.queryAllByRole("cell")).toEqual([]);
    expect(screen.queryByText(/共 .* 筆/)).toBeNull();
  });

  test("lists what each trade was, when it was open and how it ended", async () => {
    renderPanel({ [FIRST_PAGE]: RULE_PAGE });
    await screen.findByText(FIRST_PAGE_TEXT);

    expect(headers()).toEqual([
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
    expect(screen.getByRole("region", { name: "交易明細 Trades" }).getAttribute("aria-busy")).toBe(
      "false",
    );
  });

  test("states that the figures are after trading costs, even before the trades arrive", () => {
    renderPanel({ [FIRST_PAGE]: RULE_PAGE });

    expect(screen.getByRole("note").textContent).toBe(COST_NOTE);
    expect(
      screen.getByText(/「淨損益」與「淨 R」已經扣掉這筆交易的手續費、滑價與點差、資金費率/)
        .textContent,
    ).toContain("展開一列可以看未扣成本的數字");
  });

  test("warns instead when the backend says the costs were not deducted", async () => {
    renderPanel({ [FIRST_PAGE]: RULE_PAGE }, RULE_DETAIL, { ...RULE_RESULT, costs_included: false });
    await screen.findByText(FIRST_PAGE_TEXT);

    expect(screen.getByRole("note").textContent).toBe(
      "後端回報這份績效沒有扣除交易成本：不能當作績效的預期。",
    );
  });

  test("offers the symbols and the setup definitions of the backtest as filters", () => {
    renderPanel({ [FIRST_PAGE]: RULE_PAGE });

    const optionsOf = (label: string) =>
      Array.from(screen.getByLabelText<HTMLSelectElement>(label).options).map(
        (option) => option.textContent,
      );
    expect(optionsOf("標的")).toEqual(["全部", "BTC-USDT-SWAP", "ETH-USDT-SWAP"]);
    expect(optionsOf("Setup 定義")).toEqual([
      "全部",
      "breaker_retest_1h",
      "judas_swing_15m",
      "order_block_retest_1h",
      "ote_entry_1h",
      "silver_bullet_5m",
      "sweep_mss_fvg_15m",
    ]);
  });

  test("offers no definition the stored settings do not name", () => {
    const job: BacktestDetail = {
      ...RULE_DETAIL,
      spec: {
        ...RULE_DETAIL.spec,
        definitions: [
          { name: null, timeframe: "5m", description: null },
          { name: "ote_entry_1h", timeframe: "1H", description: null },
        ],
      },
    };

    renderPanel({ [FIRST_PAGE]: RULE_PAGE }, job);

    expect(screen.getByLabelText<HTMLSelectElement>("Setup 定義").options).toHaveLength(2);
  });

  test("still shows the trades when the stored settings have no definitions at all", async () => {
    const job: BacktestDetail = {
      ...RULE_DETAIL,
      spec: { ...RULE_DETAIL.spec, definitions: null },
    };

    renderPanel({ [FIRST_PAGE]: RULE_PAGE }, job);

    expect(await screen.findByText(FIRST_PAGE_TEXT)).toBeTruthy();
    expect(screen.getByLabelText<HTMLSelectElement>("Setup 定義").options).toHaveLength(1);
  });

  test.each([
    ["標的", "BTC-USDT-SWAP", "symbol=BTC-USDT-SWAP"],
    ["方向", "long", "direction=long"],
    ["Setup 定義", "ote_entry_1h", "definition=ote_entry_1h"],
    ["出場原因", "stop_loss", "exit_reason=stop_loss"],
    ["損益", "loss", "outcome=loss"],
  ])("asks the backend to filter by %s", async (label, value, param) => {
    const user = userEvent.setup();
    const filtered = filteredPath(param);
    const fetchMock = renderPanel({ [FIRST_PAGE]: RULE_PAGE, [filtered]: pageOf([BTC_TRADE], 1) });
    await screen.findByText(FIRST_PAGE_TEXT);

    await user.selectOptions(screen.getByLabelText(label), value);

    expect(await screen.findByText("第 1–1 筆，共 1 筆")).toBeTruthy();
    expect(countRequests(fetchMock, filtered)).toBe(1);
    expect(rows().map((row) => row[0])).toEqual(["3"]);
  });

  test("combines the filters that are set", async () => {
    const user = userEvent.setup();
    const bySymbol = filteredPath("symbol=ETH-USDT-SWAP");
    const bySymbolAndOutcome = filteredPath("symbol=ETH-USDT-SWAP&outcome=win");
    const fetchMock = renderPanel({
      [FIRST_PAGE]: RULE_PAGE,
      [bySymbol]: pageOf(RAW_TRADES_PAGE.data.slice(0, 2), 2),
      [bySymbolAndOutcome]: pageOf([WINNING_TRADE], 1),
    });
    await screen.findByText(FIRST_PAGE_TEXT);

    await user.selectOptions(screen.getByLabelText("標的"), "ETH-USDT-SWAP");
    await screen.findByText("第 1–2 筆，共 2 筆");
    await user.selectOptions(screen.getByLabelText("損益"), "win");

    expect(await screen.findByText("第 1–1 筆，共 1 筆")).toBeTruthy();
    expect(countRequests(fetchMock, bySymbolAndOutcome)).toBe(1);
  });

  test("asks the backend for the next page and can go back", async () => {
    const user = userEvent.setup();
    const fetchMock = renderPanel({
      [FIRST_PAGE]: RULE_PAGE,
      [SECOND_PAGE]: pageOf([BTC_TRADE], 130, 25),
    });
    await screen.findByText(FIRST_PAGE_TEXT);

    await user.click(screen.getByRole("button", { name: "下一頁" }));

    expect(await screen.findByText("第 26–26 筆，共 130 筆")).toBeTruthy();
    expect(countRequests(fetchMock, SECOND_PAGE)).toBe(1);
    await user.click(screen.getByRole("button", { name: "上一頁" }));
    expect(await screen.findByText(FIRST_PAGE_TEXT)).toBeTruthy();
  });

  test("goes back to the first page when a filter changes", async () => {
    const user = userEvent.setup();
    const filtered = filteredPath("direction=long");
    const fetchMock = renderPanel({
      [FIRST_PAGE]: RULE_PAGE,
      [SECOND_PAGE]: pageOf([BTC_TRADE], 130, 25),
      [filtered]: pageOf(RAW_TRADES_PAGE.data, 63),
    });
    await screen.findByText(FIRST_PAGE_TEXT);
    await user.click(screen.getByRole("button", { name: "下一頁" }));
    await screen.findByText("第 26–26 筆，共 130 筆");

    await user.selectOptions(screen.getByLabelText("方向"), "long");

    expect(await screen.findByText("第 1–3 筆，共 63 筆")).toBeTruthy();
    expect(countRequests(fetchMock, filtered)).toBe(1);
  });

  test("asks for the fills of a trade when its row is expanded, and shows the cost split", async () => {
    const user = userEvent.setup();
    const detailPath = tradePath(RULE_ID, 1);
    const fetchMock = renderPanel({
      [FIRST_PAGE]: RULE_PAGE,
      [detailPath]: successResponse(RAW_TRADE_DETAIL),
    });
    await screen.findByText(FIRST_PAGE_TEXT);

    await user.click(within(table()).getAllByRole("button", { name: EXPAND })[0]);

    const detail = within(document.getElementById("backtest-trade-1")!);
    expect(detail.getByText("損益（未扣成本）").nextElementSibling?.textContent).toBe("+161.43");
    expect(detail.getByText("淨損益（已扣成本）").nextElementSibling?.textContent).toBe("+153.22");
    expect(await detail.findByRole("table", { name: "成交" })).toBeTruthy();
    expect(countRequests(fetchMock, detailPath)).toBe(1);
    expect(detail.getByText("risk_reward_ok").nextElementSibling?.textContent).toBe("成立");
    expect(detail.getByText("這筆交易沒有記錄模型分數。")).toBeTruthy();
  });

  test("points the toggle at the detail only while the detail exists, and hides it on collapse", async () => {
    const user = userEvent.setup();
    renderPanel({ [FIRST_PAGE]: RULE_PAGE, [tradePath(RULE_ID, 1)]: successResponse(RAW_TRADE_DETAIL) });
    await screen.findByText(FIRST_PAGE_TEXT);
    const toggle = within(table()).getAllByRole("button", { name: EXPAND })[0];
    expect(toggle.getAttribute("aria-controls")).toBeNull();

    await user.click(toggle);
    const collapse = within(table()).getByRole("button", { name: COLLAPSE });
    expect(document.getElementById(collapse.getAttribute("aria-controls")!)).not.toBeNull();
    await user.click(collapse);

    expect(document.getElementById("backtest-trade-1")).toBeNull();
    expect(rows()).toHaveLength(3);
  });

  test("collapses the expanded rows when a filter changes", async () => {
    const user = userEvent.setup();
    const filtered = filteredPath("outcome=win");
    renderPanel({
      [FIRST_PAGE]: RULE_PAGE,
      [tradePath(RULE_ID, 1)]: successResponse(RAW_TRADE_DETAIL),
      [filtered]: pageOf([WINNING_TRADE], 46),
    });
    await screen.findByText(FIRST_PAGE_TEXT);
    await user.click(within(table()).getAllByRole("button", { name: EXPAND })[0]);
    expect(document.getElementById("backtest-trade-1")).not.toBeNull();

    await user.selectOptions(screen.getByLabelText("損益"), "win");

    await screen.findByText("第 1–1 筆，共 46 筆");
    expect(rows().map((row) => row[0])).toEqual(["1"]);
    expect(document.getElementById("backtest-trade-1")).toBeNull();
    expect(within(table()).queryByRole("button", { name: COLLAPSE })).toBeNull();
  });

  test("shows the score of the model for the trades of an AI strategy", async () => {
    const user = userEvent.setup();
    const page = tradesPath(OUT_OF_SAMPLE_DETAIL.id, AI_QUERY);
    const detailPath = tradePath(OUT_OF_SAMPLE_DETAIL.id, 1, EXPECTED_R_VARIANT);
    const fetchMock = renderPanel(
      {
        [page]: pageOf(RAW_AI_TRADES_PAGE.data, 43),
        [detailPath]: successResponse({ ...RAW_TRADE_DETAIL, fills: [], setup: null }),
      },
      OUT_OF_SAMPLE_DETAIL,
      OUT_OF_SAMPLE_RESULT,
    );
    await screen.findByText("第 1–2 筆，共 43 筆");

    expect(countRequests(fetchMock, page)).toBe(1);
    expect(headers().slice(-2)).toEqual(["分數：expected-r-lgbm v4", "明細"]);
    expect(rows().map((row) => row.slice(8, 13))).toEqual([
      ["-99.98", "-1.11 R", "9.87", "停損 Stop loss", "0.5268"],
      ["+206.22", "+2.21 R", "2.34", "停利 Take profit", "0.1499"],
    ]);
    await user.click(within(table()).getAllByRole("button", { name: EXPAND })[0]);
    const detail = within(document.getElementById("backtest-trade-1")!);
    expect(detail.getByText("expected-r-lgbm v4").nextElementSibling?.textContent).toBe("0.5268");
    await detail.findByText("後端沒有回報這筆交易的任何成交。");
    expect(countRequests(fetchMock, detailPath)).toBe(1);
  });

  test("colours the profit of each trade when none of the trades are in-sample", async () => {
    renderPanel({ [FIRST_PAGE]: RULE_PAGE });
    await screen.findByText(FIRST_PAGE_TEXT);

    expect(screen.queryByText(/績效高估/)).toBeNull();
    expect(within(mainRows()[0]).getByText("+153.22").className).toContain("text-positive-ink");
    expect(within(mainRows()[1]).getByText("-101.43").className).toContain("text-negative");
  });

  test("marks a strategy that traded in-sample and does not show its profits in the profit colour", async () => {
    // 這裡的交易列只是用來看顏色：樣本裡同一個模型的交易來自另一個回測。
    const page = tradesPath(IN_SAMPLE_DETAIL.id, AI_QUERY);
    renderPanel({ [page]: pageOf(RAW_AI_TRADES_PAGE.data, 183) }, IN_SAMPLE_DETAIL, IN_SAMPLE_RESULT);
    await screen.findByText("第 1–2 筆，共 183 筆");

    expect(screen.getByText("含樣本內 135 / 183 筆：績效高估")).toBeTruthy();
    const profit = within(mainRows()[1]).getByText("+206.22");
    expect(profit.className).toContain("text-ink");
    expect(profit.className).not.toContain("text-positive-ink");
  });

  test("does not show the profits of a strategy with an unknown training period in the profit colour", async () => {
    const result = { ...IN_SAMPLE_RESULT, in_sample_trades: null, out_of_sample_from: null };
    const page = tradesPath(IN_SAMPLE_DETAIL.id, AI_QUERY);
    renderPanel({ [page]: pageOf(RAW_AI_TRADES_PAGE.data, 183) }, IN_SAMPLE_DETAIL, result);
    await screen.findByText("第 1–2 筆，共 183 筆");

    expect(screen.getByText("不知道樣本外的界線：不能當作模型有效的證據")).toBeTruthy();
    const profit = within(mainRows()[1]).getByText("+206.22");
    expect(profit.className).toContain("text-ink");
    expect(profit.className).not.toContain("text-positive-ink");
  });

  test("says the strategy has no trades when nothing is filtered", async () => {
    const page = tradesPath(
      IN_SAMPLE_DETAIL.id,
      `variant=${encodeURIComponent(LR_VARIANT)}&limit=25&offset=0`,
    );
    renderPanel({ [page]: pageOf([], 0) }, IN_SAMPLE_DETAIL, NO_TRADES_RESULT);

    expect(await screen.findByText("這個策略沒有任何交易。")).toBeTruthy();
    expect(screen.getByText("共 0 筆")).toBeTruthy();
    expect(screen.queryByRole("group", { name: "交易明細" })).toBeNull();
  });

  test("says no trade matches when a filter leaves nothing", async () => {
    const user = userEvent.setup();
    const filtered = filteredPath("exit_reason=trailing_stop");
    renderPanel({ [FIRST_PAGE]: RULE_PAGE, [filtered]: pageOf([], 0) });
    await screen.findByText(FIRST_PAGE_TEXT);

    await user.selectOptions(screen.getByLabelText("出場原因"), "trailing_stop");

    expect(await screen.findByText("沒有符合篩選條件的交易。")).toBeTruthy();
    expect(screen.getByText("共 0 筆")).toBeTruthy();
    expect(selectValue("出場原因")).toBe("trailing_stop");
  });

  test("reports the backend error instead of a table when the backtest has no results yet", async () => {
    renderPanel({ [FIRST_PAGE]: NOT_READY_RESPONSE });

    expect(await screen.findByText("無法取得交易明細")).toBeTruthy();
    expect(screen.getByText("BACKTEST_NOT_READY · HTTP 409")).toBeTruthy();
    expect(screen.queryByRole("group", { name: "交易明細" })).toBeNull();
    expect(screen.queryByRole("button", { name: "下一頁" })).toBeNull();
    expect(screen.getByRole("note").textContent).toBe(COST_NOTE);
  });

  test("shows the trades after a retry succeeds", async () => {
    const user = userEvent.setup();
    const routes: Record<string, StubResponse> = { [FIRST_PAGE]: BACKEND_UNREACHABLE_RESPONSE };
    const fetchMock = renderPanel(routes);
    await screen.findByText("無法取得交易明細");
    routes[FIRST_PAGE] = RULE_PAGE;

    await user.click(screen.getByRole("button", { name: "重試" }));

    expect(await screen.findByText(FIRST_PAGE_TEXT)).toBeTruthy();
    expect(countRequests(fetchMock, FIRST_PAGE)).toBe(2);
  });

  test("keeps the trades and says they are stale when a refresh fails", async () => {
    const routes: Record<string, StubResponse> = { [FIRST_PAGE]: RULE_PAGE };
    stubBackend(routes);
    const { queryClient, wrapper } = createQueryTestContext();
    render(<TradesPanel job={RULE_DETAIL} result={RULE_RESULT} />, { wrapper });
    await screen.findByText(FIRST_PAGE_TEXT);
    routes[FIRST_PAGE] = BACKEND_UNREACHABLE_RESPONSE;

    await queryClient.refetchQueries();

    await waitFor(() =>
      expect(screen.getByText(/無法更新，顯示的是先前取得的資料/).textContent).toContain(
        "BACKEND_UNREACHABLE",
      ),
    );
    expect(rows()).toHaveLength(3);
  });

  test("starts over with no filters and the first page when another strategy is selected", async () => {
    const user = userEvent.setup();
    const job = OUT_OF_SAMPLE_DETAIL;
    const rulePage = tradesPath(job.id);
    const filtered = tradesPath(job.id, "variant=rule&limit=25&offset=0&symbol=ETH-USDT-SWAP");
    const aiPage = tradesPath(job.id, AI_QUERY);
    const fetchMock = stubBackend({
      [rulePage]: pageOf(RAW_TRADES_PAGE.data, 106),
      [filtered]: pageOf(RAW_TRADES_PAGE.data.slice(0, 2), 2),
      [tradePath(job.id, 1)]: successResponse(RAW_TRADE_DETAIL),
      [aiPage]: pageOf(RAW_AI_TRADES_PAGE.data, 43),
    });
    const { wrapper } = createQueryTestContext();
    const { rerender } = render(
      <TradesPanel job={job} result={resultOf(job, "rule")} />,
      { wrapper },
    );
    await screen.findByText("第 1–3 筆，共 106 筆");
    await user.selectOptions(screen.getByLabelText("標的"), "ETH-USDT-SWAP");
    await screen.findByText("第 1–2 筆，共 2 筆");
    await user.click(within(table()).getAllByRole("button", { name: EXPAND })[0]);

    rerender(<TradesPanel job={job} result={OUT_OF_SAMPLE_RESULT} />);

    expect(await screen.findByText("第 1–2 筆，共 43 筆")).toBeTruthy();
    expect(countRequests(fetchMock, aiPage)).toBe(1);
    expect(selectValue("標的")).toBe("");
    expect(within(table()).queryByRole("button", { name: COLLAPSE })).toBeNull();
  });
});
