// @vitest-environment happy-dom
import { act, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test, vi } from "vitest";

import type { PaperPollInterval } from "@/hooks/usePaperTrading";
import {
  DATA_WARNING,
  NEW_ID,
  paperLedgerPath,
  RAW_EMPTY_PERFORMANCE,
  RAW_METRICS,
  RAW_PERFORMANCE,
  RAW_SMALL_SAMPLE_PERFORMANCE,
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

import { PaperPerformanceReport } from "./PaperPerformanceReport";

const PATH = paperLedgerPath("performance");
const POLL_MS = 30_000;
const COST_NOTE = "以下績效皆已扣除交易成本（手續費、滑價與點差、資金費率）。";
const SCOPE_NOTE =
  "期末權益、淨損益、總報酬率、每月報酬與回撤包含還持有的部位的未實現損益（以 as_of 那一根的收盤價計算）；勝率、獲利因子、平均 R、成本拆分與「未扣成本」的對照數字只算已經出場的交易。";
const OPEN_COST_NOTE =
  "還持有的部位已經付的手續費與資金費率已經從餘額扣除，但不在成本拆分裡；還持有部位時，「未扣成本」的數字不能直接和總報酬率、淨損益相減。";

function renderReport(
  response: StubResponse = successResponse(RAW_PERFORMANCE),
  pollInterval: PaperPollInterval = false,
  sessionId = RUNNING_ID,
) {
  const path = paperLedgerPath("performance", sessionId);
  const routes = { [path]: response };
  const fetchMock = stubBackend(routes);
  renderWithProviders(<PaperPerformanceReport pollInterval={pollInterval} sessionId={sessionId} />);
  return { routes, fetchMock };
}

function card(): HTMLElement {
  return screen.getByRole("region", { name: "績效報告 Performance" });
}

/** 總覽裡每一項的名稱與值。 */
function overview(): Record<string, string | null | undefined> {
  const list = screen.getByLabelText("總覽");
  return Object.fromEntries(
    within(list)
      .getAllByRole("term")
      .map((term) => [term.textContent, term.nextElementSibling?.textContent]),
  );
}

/** 報告裡每一則說明的文字，依畫面上的順序。 */
function notes(): (string | null)[] {
  return within(card())
    .getAllByRole("note")
    .map((note) => note.textContent);
}

function headings(): (string | null)[] {
  return within(card())
    .getAllByRole("heading", { level: 3 })
    .map((heading) => heading.textContent);
}

function tableRows(label: string): (string | null)[][] {
  return within(screen.getByRole("group", { name: label }))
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

describe("PaperPerformanceReport", () => {
  test("says it is loading and shows no figure before the report arrives", () => {
    const { fetchMock } = renderReport();

    expect(screen.getByRole("status").textContent).toBe("正在讀取績效報告…");
    expect(card().getAttribute("aria-busy")).toBe("true");
    expect(screen.queryAllByRole("term")).toEqual([]);
    expect(countRequests(fetchMock, PATH)).toBe(1);
  });

  test("shows the overall result net of costs", async () => {
    renderReport();
    await screen.findByLabelText("總覽");

    expect(overview()).toMatchObject({
      總報酬率: "-15.91%",
      淨損益: "-1,591.47",
      起始權益: "10,000.00",
      期末權益: "8,408.53",
      模擬交易天數: "344 天",
      交易筆數: "130獲利 46 · 虧損 84 · 持平 0",
      勝率: "35.4%95% 區間 27.7% ～ 43.9%",
      獲利因子: "0.76",
      "期望值（每筆平均淨損益）": "-12.24",
      "平均 R": "-0.20 R95% 區間 -0.49 R ～ +0.11 R",
    });
  });

  test("states the moment, the costs and the warnings above the figures", async () => {
    renderReport();
    await screen.findByLabelText("總覽");

    expect(notes().slice(0, 3)).toEqual([
      "以下是處理到 2026-12-26 05:00 UTC 的內容，不是即時報價。",
      SCOPE_NOTE,
      OPEN_COST_NOTE,
    ]);
    expect(notes()).toContain(COST_NOTE);
    expect(
      within(screen.getByRole("note", { name: "市場資料與模型的提醒" }))
        .getAllByRole("listitem")
        .map((item) => item.textContent),
    ).toEqual([DATA_WARNING]);
    expect(
      within(screen.getByRole("note", { name: "績效報告的提醒" }))
        .getAllByRole("listitem")
        .map((item) => item.textContent),
    ).toEqual(RAW_METRICS.warnings);
  });

  test("states which figures include unrealised profit and which only count closed trades", async () => {
    renderReport(successResponse(RAW_SMALL_SAMPLE_PERFORMANCE));
    await screen.findByLabelText("總覽");

    expect(notes()).toContain(SCOPE_NOTE);
    expect(card().textContent).not.toMatch(/(期末權益|淨損益|總報酬率)[^；。]*只算已經出場/);
  });

  test("says that costs already paid by open positions are missing from the cost breakdown", async () => {
    renderReport();
    await screen.findByLabelText("總覽");

    expect(notes()).toContain(OPEN_COST_NOTE);
  });

  test("lists no report warnings when the stored report carries none", async () => {
    const metricsWithoutWarnings = { ...RAW_METRICS, warnings: null };
    renderReport(successResponse({ ...RAW_PERFORMANCE, metrics: metricsWithoutWarnings }));

    await screen.findByLabelText("總覽");

    expect(screen.queryByRole("note", { name: "績效報告的提醒" })).toBeNull();
    expect(screen.getByRole("note", { name: "市場資料與模型的提醒" })).toBeTruthy();
  });

  test("makes no claim about a small sample when there are enough trades", async () => {
    renderReport();
    await screen.findByLabelText("總覽");

    expect(screen.queryByText("樣本太少")).toBeNull();
  });

  test("says the statistics are not evidence when there are fewer than thirty trades", async () => {
    renderReport(successResponse(RAW_SMALL_SAMPLE_PERFORMANCE));

    expect((await screen.findByText("樣本太少")).parentElement?.textContent).toContain(
      "這些統計不能當作策略有效或無效的證據",
    );
    expect(overview()["交易筆數"]).toContain("3");
  });

  test("warns instead when the backend says the costs were not deducted", async () => {
    renderReport(successResponse({ ...RAW_PERFORMANCE, costs_included: false }));

    await screen.findByLabelText("總覽");

    expect(notes()).toContain("後端回報這份績效沒有扣除交易成本：不能當作績效的預期。");
    expect(notes()).not.toContain(COST_NOTE);
  });

  test("reuses every section of the backtest report", async () => {
    renderReport();
    await screen.findByLabelText("總覽");

    expect(headings()).toEqual([
      "總覽 Overview",
      "最大回撤 Max Drawdown",
      "風險調整後的報酬 Risk-adjusted",
      "多 / 空表現 Long & Short",
      "持有時間與連續勝敗 Holding & Streaks",
      "每月報酬 Monthly Returns",
      "交易成本 Costs",
      "未扣成本（對照用）Before Costs",
      "訊號、決策與進場單 Signals, Decisions & Orders",
    ]);
  });

  test("never calls the account a backtest", async () => {
    renderReport();
    await screen.findByLabelText("總覽");

    expect(card().textContent).not.toContain("回測");
    expect(screen.getByText("模擬交易結束時強制平倉")).toBeTruthy();
  });

  test("rewords every text the backend put in the report, so none of it says backtest", async () => {
    const metrics = {
      ...RAW_METRICS,
      sharpe: { value: null, reason: "回測不到 30 天，不計算年化的比值" },
      sortino: { value: null, reason: "回測期間沒有虧損的日子" },
      calmar: { value: null, reason: null },
      win_rate: null,
      unavailable: {
        win_rate: "回測沒有任何交易",
        calmar: "回測期間沒有回撤",
        tail_ratio: "回測的交易太少",
      },
      warnings: ["回測期間不到 30 天，年化的數字沒有意義"],
    };
    const warnings = ["回測用的市場資料有缺口"];
    renderReport(successResponse({ ...RAW_PERFORMANCE, metrics, warnings }));
    await screen.findByLabelText("總覽");

    const text = card().textContent ?? "";
    expect(text).not.toContain("回測");
    expect(text).toContain("模擬交易不到 30 天，不計算年化的比值");
    expect(text).toContain("模擬交易期間沒有虧損的日子");
    expect(text).toContain("模擬交易期間沒有回撤");
    expect(text).toContain("模擬交易沒有任何交易");
    expect(text).toContain("模擬交易的交易太少");
    expect(text).toContain("模擬交易期間不到 30 天，年化的數字沒有意義");
    expect(text).toContain("模擬交易用的市場資料有缺口");
  });

  test("names the entry orders that were cancelled because the account stopped", async () => {
    const metrics = { ...RAW_METRICS, orders: { filled: 4, session_end: 2 } };
    renderReport(successResponse({ ...RAW_PERFORMANCE, metrics }));
    await screen.findByLabelText("總覽");

    expect(tableRows("進場單的結果")).toEqual([
      ["成交", "4"],
      ["模擬交易停止時取消", "2"],
    ]);
  });

  test("does not colour the result as a profit or a loss", async () => {
    renderReport();
    await screen.findByLabelText("總覽");

    const overall = screen.getByLabelText("總覽");
    expect(overall.querySelector(".text-positive-ink, .text-negative")).toBeNull();
  });

  test("says there is no report yet, without any zero, before the first candle", async () => {
    renderReport(successResponse(RAW_EMPTY_PERFORMANCE), false, NEW_ID);

    expect(
      await screen.findByText(
        "還沒有資料：這個帳戶還沒處理過任何一根 K 線，沒有績效報告。交易累積到 30 筆以上，統計量才有參考價值。",
      ),
    ).toBeTruthy();
    expect(screen.queryAllByRole("term")).toEqual([]);
    expect(screen.queryByRole("heading", { level: 3 })).toBeNull();
  });

  test("shows the error and retries when the report cannot be loaded", async () => {
    const user = userEvent.setup();
    const { routes } = renderReport(BACKEND_UNREACHABLE_RESPONSE);
    expect(await screen.findByText("無法取得績效報告")).toBeTruthy();

    routes[PATH] = successResponse(RAW_PERFORMANCE);
    await user.click(screen.getByRole("button", { name: "重試" }));

    expect(await screen.findByLabelText("總覽")).toBeTruthy();
  });

  test("keeps the report it has and says it was not updated when a refresh fails", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const { routes, fetchMock } = renderReport(successResponse(RAW_PERFORMANCE), POLL_MS);
    await screen.findByLabelText("總覽");

    routes[PATH] = BACKEND_UNREACHABLE_RESPONSE;
    await act(() => vi.advanceTimersByTimeAsync(POLL_MS));

    expect(await screen.findByText(/無法更新，顯示的是先前取得的資料/)).toBeTruthy();
    expect(overview()["總報酬率"]).toBe("-15.91%");
    expect(countRequests(fetchMock, PATH)).toBe(2);
  });
});
