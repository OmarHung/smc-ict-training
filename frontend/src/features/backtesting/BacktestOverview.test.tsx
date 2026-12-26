// @vitest-environment happy-dom
import { render, screen, within } from "@testing-library/react";
import { describe, expect, test, vi } from "vitest";

import {
  EXPECTED_R_MODEL_ID,
  FAILED_DETAIL,
  IN_SAMPLE_DETAIL,
  LGBM_MODEL_ID,
  OUT_OF_SAMPLE_DETAIL,
  PENDING_DETAIL,
  RULE_DETAIL,
} from "@/test/backtestFixtures";
import type { BacktestDetail } from "@/types/backtest";

import { BacktestOverview } from "./BacktestOverview";

vi.mock("next/link", () => import("@/test/LinkStub"));

const DATA_WARNINGS = "資料的提醒";
const NO_AI_FILTERS = "沒有設定 AI 過濾：這個回測只有純規則策略。";
const NO_SOURCE = "這個回測還沒有記錄使用的資料：開始讀取市場資料之後才會有。";

function renderOverview(job: BacktestDetail) {
  return render(<BacktestOverview job={job} />);
}

function factOf(label: string): string | null {
  const term = screen.getAllByText(label).find((element) => element.tagName === "DT");
  if (term === undefined) {
    throw new Error(`找不到「${label}」這一項`);
  }
  return term.nextElementSibling?.textContent ?? null;
}

describe("BacktestOverview", () => {
  test("shows every data warning of the job in full, without any interaction", () => {
    renderOverview(RULE_DETAIL);

    const warnings = within(screen.getByRole("note", { name: DATA_WARNINGS }));
    expect(warnings.getAllByRole("listitem").map((item) => item.textContent)).toEqual(
      RULE_DETAIL.warnings,
    );
    expect(RULE_DETAIL.warnings).toHaveLength(2);
    expect(warnings.getByText(/^資料沒有涵蓋整個回測範圍：BTC-USDT-SWAP 5m 的暖機資料不足/)).toBeTruthy();
    expect(warnings.getByText(/^資金費率的資料不完整：BTC-USDT-SWAP 的資金費率從/)).toBeTruthy();
  });

  test("puts the data warnings before everything else and never inside a collapsed block", () => {
    const { container } = renderOverview(RULE_DETAIL);

    const warnings = screen.getByRole("note", { name: DATA_WARNINGS });
    const firstHeading = screen.getAllByRole("heading")[0] as HTMLElement;
    expect(
      warnings.compareDocumentPosition(firstHeading) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
    expect(container.querySelector("details")).toBeNull();
    expect(screen.queryByRole("button")).toBeNull();
  });

  test("does not show a warning block when the backend raised no data warning", () => {
    renderOverview(OUT_OF_SAMPLE_DETAIL);

    expect(OUT_OF_SAMPLE_DETAIL.warnings).toEqual([]);
    expect(screen.queryByRole("note", { name: DATA_WARNINGS })).toBeNull();
  });

  test("groups the job, the stored spec and the data that was read under their own headings", () => {
    renderOverview(RULE_DETAIL);

    expect(screen.getAllByRole("heading").map((heading) => heading.textContent)).toEqual([
      "工作 Job",
      "設定 Spec",
      "撮合與交易成本 Execution",
      "帳戶 Account",
      "風險限制 Risk",
      "AI 過濾 AI filters",
      "暖機與版本 Versions",
      "使用的資料 Data",
      "K 線 Candles",
      "資金費率 Funding rates",
    ]);
  });

  test("shows when the backtest ran, what it covered and how to recognise its settings", () => {
    renderOverview(RULE_DETAIL);

    expect(factOf("狀態與階段")).toBe("完成");
    expect(factOf("回測範圍")).toBe("2026-01-15 00:00 UTC → 2026-12-25 00:00 UTC");
    expect(factOf("標的")).toBe("BTC-USDT-SWAP、ETH-USDT-SWAP");
    expect(factOf("完成時間")).toBe("2026-12-26 04:23:05 UTC");
    expect(factOf("設定指紋 spec_fingerprint")).toBe("ccd0f60cbf92639f");
    expect(factOf("回測編號")).toBe("4a29195b-10bb-4fb4-a106-939f2b25c50f");
  });

  test("summarises the costs, the account and the risk limits the backtest ran under", () => {
    renderOverview(RULE_DETAIL);

    expect(factOf("進場方式 entry_order")).toBe("限價單 Limit");
    expect(factOf("成交規則 fill_rule")).toBe("價格要越過 Through");
    expect(factOf("Taker 手續費 taker_fee_pct")).toBe("0.05%");
    expect(factOf("滑價 slippage_pct")).toBe("0.02%");
    expect(factOf("資金費率 apply_funding")).toBe("計入");
    expect(factOf("起始資金 initial_equity")).toBe("10,000.00");
    expect(factOf("每筆風險占權益 sizing.risk_pct")).toBe("1%");
    expect(factOf("最大回撤上限 max_drawdown_pct")).toBe("20%");
    expect(factOf("暖機天數 warmup_days")).toBe("90 天");
  });

  test("says a rule-only backtest has no ai filter", () => {
    renderOverview(RULE_DETAIL);

    expect(screen.getByText(NO_AI_FILTERS)).toBeTruthy();
  });

  test("names each ai filter after the strategy it produced", () => {
    renderOverview(IN_SAMPLE_DETAIL);

    expect(screen.queryByText(NO_AI_FILTERS)).toBeNull();
    expect(factOf("AI 過濾 1")).toBe(
      `規則 + setup-outcome-lgbm v4（分數 ≥ 0.4） · 模型編號 ${LGBM_MODEL_ID}`,
    );
    expect(factOf("AI 過濾 3")).toBe(
      `規則 + expected-r-lgbm v4（分數 ≥ 0） · 模型編號 ${EXPECTED_R_MODEL_ID}`,
    );
  });

  test("shows the market data the backtest actually read", () => {
    renderOverview(RULE_DETAIL);

    expect(screen.getByRole("group", { name: "使用的 K 線" })).toBeTruthy();
    expect(screen.getByRole("group", { name: "使用的資金費率" })).toBeTruthy();
    expect(factOf("資料檢查碼 source_data_version")).toBe(RULE_DETAIL.source_data_version);
  });

  test("shows dashes and no data source for a backtest that has not started", () => {
    renderOverview(PENDING_DETAIL);

    expect(factOf("狀態與階段")).toBe("等待中");
    expect(factOf("開始時間")).toBe("—");
    expect(factOf("完成時間")).toBe("—");
    expect(screen.getByText(NO_SOURCE)).toBeTruthy();
    expect(screen.queryByRole("group")).toBeNull();
  });

  test("shows the stage a failed backtest stopped at", () => {
    renderOverview(FAILED_DETAIL);

    expect(factOf("狀態與階段")).toBe("失敗（階段：偵測 Setup Detecting）");
  });

  test("links the replayed LLM reviews instead of calling it a rules-only backtest", () => {
    renderOverview({
      ...RULE_DETAIL,
      spec: { ...RULE_DETAIL.spec, llm_reviews: [{ review_set_id: "review-1" }] },
    });

    const link = screen.getByRole("link", { name: "審查 review-1" });
    expect(link.getAttribute("href")).toBe("/agents/reviews/review-1");
    expect(screen.queryByText(NO_AI_FILTERS)).toBeNull();
  });
});
