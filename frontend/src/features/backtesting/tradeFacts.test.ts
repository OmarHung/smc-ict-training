import { describe, expect, test } from "vitest";

import type { Fact } from "@/components/FactList";
import { AI_TRADES, TRADE_DETAIL, TRADES } from "@/test/backtestFixtures";
import type { BacktestTrade, TradeSetup } from "@/types/backtest";

import {
  formatEvidenceValue,
  listConditionFacts,
  listContextFacts,
  listCostFacts,
  listEvidenceFacts,
  listPlanFacts,
  listScoreFacts,
  listSetupFacts,
  tradeCost,
} from "./tradeFacts";

function tradeAt(trades: readonly BacktestTrade[], index: number): BacktestTrade {
  const trade = trades[index];
  if (trade === undefined) {
    throw new Error(`樣本沒有第 ${index + 1} 筆交易`);
  }
  return trade;
}

/** 純規則策略停利出場的一筆：沒有滑價。 */
const WINNING_TRADE = tradeAt(TRADES, 0);
/** 停損出場的一筆：吃單出場，有滑價。 */
const LOSING_TRADE = tradeAt(TRADES, 1);
/** 持倉跨過資金費率結算、收到資金費率的一筆。 */
const FUNDED_TRADE = tradeAt(AI_TRADES, 1);

function requireSetup(): TradeSetup {
  if (TRADE_DETAIL.setup === null) {
    throw new Error("交易明細的樣本沒有 Setup");
  }
  return TRADE_DETAIL.setup;
}

const SETUP = requireSetup();

/** 所有欄位都沒有記錄的 Setup。 */
const BLANK_SETUP: TradeSetup = {
  status: null,
  htf_bias: null,
  setup_type: null,
  definition_version: null,
  expires_at: null,
  entry_price: null,
  stop_loss: null,
  take_profit: null,
  risk_reward: null,
  reference_price: null,
  entry_zone: null,
  conditions: null,
  optional_met: null,
  hit_exclusions: null,
  failed_required: null,
  evidence: null,
};

function toRecord(facts: readonly Fact[]): Record<string, string> {
  return Object.fromEntries(facts.map((fact) => [fact.label, fact.value]));
}

describe("tradeCost", () => {
  test("adds fees and slippage", () => {
    expect(tradeCost(LOSING_TRADE)).toBeCloseTo(15.1484, 4);
  });

  test("subtracts funding the position received", () => {
    expect(FUNDED_TRADE.funding).toBeLessThan(0);
    expect(tradeCost(FUNDED_TRADE)).toBeCloseTo(2.339, 3);
  });
});

describe("listCostFacts", () => {
  test("walks from the profit before costs down to the net profit", () => {
    expect(listCostFacts(LOSING_TRADE)).toEqual([
      { label: "損益（未扣成本）", value: "-86.28" },
      { label: "手續費", value: "11.17" },
      { label: "滑價與點差", value: "3.98" },
      { label: "資金費率（負值是收入）", value: "0.00" },
      { label: "淨損益（已扣成本）", value: "-101.43" },
      { label: "R（未扣成本）", value: "-1.00 R" },
      { label: "淨 R（已扣成本）", value: "-1.18 R" },
    ]);
  });

  test("shows funding that was received as a negative cost", () => {
    const facts = toRecord(listCostFacts(FUNDED_TRADE));

    expect(facts["資金費率（負值是收入）"]).toBe("-0.45");
    expect(facts["淨損益（已扣成本）"]).toBe("+206.22");
  });
});

describe("listPlanFacts", () => {
  test("lists the plan and the size of the position", () => {
    expect(listPlanFacts(WINNING_TRADE)).toEqual([
      { label: "Setup 編號", value: "1056700c6aeee6153c0ba9a1" },
      { label: "Setup 成立時間", value: "2026-01-15 19:15 UTC" },
      { label: "進場價", value: "3,287.51" },
      { label: "停損", value: "3,274.52" },
      { label: "停利", value: "3,313.48" },
      { label: "口數", value: "62.16" },
      { label: "名目金額", value: "20,435.16" },
      { label: "起始風險（1 R）", value: "80.75" },
    ]);
  });
});

describe("listContextFacts", () => {
  test("names the sessions and the market regime at entry", () => {
    expect(listContextFacts(WINNING_TRADE)).toEqual([
      { label: "交易時段", value: "new_york_pm、silver_bullet_pm" },
      { label: "趨勢", value: "多頭趨勢 Bull" },
      { label: "波動", value: "高波動 High" },
    ]);
  });

  test("says the trade was outside every session instead of leaving it blank", () => {
    const facts = toRecord(listContextFacts({ ...WINNING_TRADE, sessions: [] }));

    expect(facts["交易時段"]).toBe("不在任何時段");
  });

  test("shows a dash for a regime the backend does not know", () => {
    const facts = toRecord(listContextFacts({ ...WINNING_TRADE, trend: null, volatility: null }));

    expect(facts["趨勢"]).toBe("—");
    expect(facts["波動"]).toBe("—");
  });
});

describe("listScoreFacts", () => {
  test("has nothing to list for a rule-only trade", () => {
    expect(listScoreFacts(WINNING_TRADE.scores)).toEqual([]);
  });

  test("lists the score each model gave at entry", () => {
    expect(listScoreFacts(FUNDED_TRADE.scores)).toEqual([
      { label: "expected-r-lgbm v4", value: "0.1499" },
    ]);
  });

  test("shows a dash, not zero, for a score that could not be computed", () => {
    expect(listScoreFacts({ "setup-outcome-lr v4": null })).toEqual([
      { label: "setup-outcome-lr v4", value: "—" },
    ]);
  });
});

describe("listSetupFacts", () => {
  test("lists the plan the rule engine produced and the condition groups", () => {
    expect(toRecord(listSetupFacts(SETUP))).toEqual({
      狀態: "valid",
      "Setup 類型": "silver_bullet",
      定義版本: "1.0.0",
      高週期方向: "bullish",
      成立當下的價格: "3,288.99",
      進場區間: "3,287.49 ～ 3,287.51",
      計畫的進場價: "3,287.51",
      計畫的停損: "3,274.52478571",
      計畫的停利: "3,313.48042857",
      風險報酬比: "2.00",
      到期時間: "2026-01-15 20:00 UTC",
      成立的選配條件: "favourable_price_zone、after_sweep",
      命中的排除條件: "無",
      沒有通過的必要條件: "無",
    });
  });

  test("shows dashes for everything a setup did not record", () => {
    const values = listSetupFacts(BLANK_SETUP).map((fact) => fact.value);

    expect(new Set(values)).toEqual(new Set(["—"]));
  });

  test("shows a dash for an entry zone that is missing a bound", () => {
    const facts = toRecord(listSetupFacts({ ...SETUP, entry_zone: { low: 3287.49, high: null } }));

    expect(facts["進場區間"]).toBe("—");
  });
});

describe("listConditionFacts", () => {
  test("says for every condition whether it held", () => {
    const facts = toRecord(listConditionFacts(SETUP));

    expect(facts.risk_reward_ok).toBe("成立");
    expect(facts.stop_too_wide).toBe("不成立");
    expect(Object.keys(facts)).toHaveLength(9);
  });

  test("has nothing to list when no conditions were recorded", () => {
    expect(listConditionFacts(BLANK_SETUP)).toEqual([]);
  });
});

describe("formatEvidenceValue", () => {
  test.each([
    ["a number", 9.95214285714282, "9.95214286"],
    ["text", "risk_multiple", "risk_multiple"],
    ["a flag that is set", true, "是"],
    ["a flag that is not set", false, "否"],
    ["nothing", null, "—"],
    ["a value that is absent", undefined, "—"],
    ["a list", ["asia", "london"], '["asia","london"]'],
  ])("renders %s as plain text", (_label, value, expected) => {
    expect(formatEvidenceValue(value)).toBe(expected);
  });

  test("renders a nested object as json text", () => {
    expect(formatEvidenceValue({ top: 3287.51, kind: "fvg" })).toBe('{"top":3287.51,"kind":"fvg"}');
  });
});

describe("listEvidenceFacts", () => {
  test("lists what the rule engine recorded as the basis of the setup", () => {
    const facts = toRecord(listEvidenceFacts(SETUP));

    expect(facts.atr).toBe("9.95214286");
    expect(facts.anchor).toBe("fvg:2026-01-15T19:05:00+00:00");
    expect(facts.stop_anchor).toBe("3,275.52");
    expect(facts.target_source).toBe("risk_multiple");
    expect(facts.window).toBe(
      '{"end":"2026-01-15T20:00:00+00:00","name":"silver_bullet_pm","start":"2026-01-15T19:00:00+00:00"}',
    );
  });

  test("has nothing to list when no evidence was recorded", () => {
    expect(listEvidenceFacts(BLANK_SETUP)).toEqual([]);
  });
});
