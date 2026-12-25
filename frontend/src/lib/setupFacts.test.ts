import { describe, expect, test } from "vitest";

import { LONG_SAMPLE, LONG_SETUP, OPEN_SETUP, UNFILLED_SETUP } from "@/test/datasetFixtures";

import { formatFixed } from "./format";
import {
  formatR,
  listConditionFacts,
  listConditionStates,
  listContextFacts,
  listFeatureFacts,
  listHindsightFacts,
  listPlanFacts,
  listTimingFacts,
  type SetupFact,
} from "./setupFacts";
import {
  describeDirection,
  describeOutcome,
  describeResolution,
  describeSplit,
} from "./setupLabels";

const oneDecimal = (price: number) => formatFixed(price, 1);

function lines(facts: readonly SetupFact[]): string[] {
  return facts.map((fact) => `${fact.label}：${fact.value}`);
}

describe("setup labels", () => {
  test("names the codes the backend uses", () => {
    expect(describeDirection("long")).toBe("做多 Long");
    expect(describeOutcome("tp_first")).toBe("先到停利 TP first");
    expect(describeResolution("conservative_same_bar")).toBe("保守假設（同一根 K 線，視為停損）");
    expect(describeSplit("purged")).toBe("剔除 Purged");
  });

  test("shows a code it has never seen as it is", () => {
    expect(describeDirection("flat")).toBe("flat");
    expect(describeOutcome("partial_fill")).toBe("partial_fill");
    expect(describeResolution("tick_data")).toBe("tick_data");
    expect(describeSplit("holdout")).toBe("holdout");
  });
});

describe("formatR", () => {
  test("shows the result in units of risk with its sign", () => {
    expect(formatR(2)).toBe("+2.00 R");
    expect(formatR(-1)).toBe("-1.00 R");
    expect(formatR(0)).toBe("0.00 R");
  });
});

describe("listTimingFacts", () => {
  test("says when the setup formed and when it would be cancelled", () => {
    expect(lines(listTimingFacts(LONG_SETUP))).toEqual([
      "成立時間 detected_at：2026-12-25 13:00 UTC",
      "到期 expires_at：2026-12-26 13:00 UTC",
    ]);
  });
});

describe("listPlanFacts", () => {
  test("lists the entry zone, entry, stop, target, price at detection and reward to risk", () => {
    expect(lines(listPlanFacts(LONG_SETUP, oneDecimal))).toEqual([
      "進場區域 Entry Zone：48,990.0 – 49,010.0",
      "進場 Entry：49,000.0",
      "停損 Stop Loss：48,960.0",
      "停利 Take Profit：49,080.0",
      "成立時價格 reference_price：49,005.0",
      "風報比 RR：2",
    ]);
  });
});

describe("listContextFacts", () => {
  test("describes what was known when the setup formed", () => {
    expect(lines(listContextFacts(LONG_SETUP))).toEqual([
      "定義：order_block_retest_1h（v1.0.0）",
      "模型：ORDER_BLOCK_RETEST",
      "方向：做多 Long",
      "HTF Bias：bullish",
      "時段 Sessions：new_york、new_york_killzone",
      "趨勢 trend_regime：bull_trend",
      "波動 volatility_regime：normal_volatility",
    ]);
  });

  test("uses a dash for what was not known and says when there was no session", () => {
    expect(lines(listContextFacts(UNFILLED_SETUP)).slice(3)).toEqual([
      "HTF Bias：—",
      "時段 Sessions：無",
      "趨勢 trend_regime：—",
      "波動 volatility_regime：—",
    ]);
  });
});

describe("listConditionFacts", () => {
  test("lists the conditions that decided the status, or says there were none", () => {
    const rejected = { ...LONG_SETUP, failed_required: ["displacement"], hit_exclusions: ["news_window"] };

    expect(lines(listConditionFacts(rejected))).toEqual([
      "未通過的必要條件 failed_required：displacement",
      "碰到的排除條件 hit_exclusions：news_window",
      "成立的加分條件 optional_met：in_killzone",
    ]);
    expect(lines(listConditionFacts(UNFILLED_SETUP))).toEqual([
      "未通過的必要條件 failed_required：無",
      "碰到的排除條件 hit_exclusions：無",
      "成立的加分條件 optional_met：無",
    ]);
  });
});

describe("listConditionStates", () => {
  test("says for every condition whether it held at that moment", () => {
    expect(lines(listConditionStates(LONG_SETUP))).toEqual([
      "htf_bias_aligned：成立",
      "displacement：成立",
      "in_killzone：成立",
      "news_window：不成立",
    ]);
  });
});

describe("listFeatureFacts", () => {
  test("lists the features by name and uses a dash for one that was not known yet", () => {
    expect(lines(listFeatureFacts(LONG_SAMPLE))).toEqual([
      "atr_ratio：1.25",
      "cond_liquidity_sweep：—",
      "htf_range_position：0.32",
    ]);
  });
});

describe("listHindsightFacts", () => {
  test("describes the result of a filled setup", () => {
    expect(lines(listHindsightFacts(LONG_SETUP, oneDecimal))).toEqual([
      "結果 outcome：先到停利 TP first",
      "停利 is_win：是",
      "進場時間 entry_time：2026-12-25 14:00 UTC",
      "出場時間 exit_time：2026-12-25 15:00 UTC",
      "出場價 exit_price：49,080.0",
      "R realized_r：+2.00 R",
      "R（扣除成本）realized_r_net：+1.94 R",
      "MFE：+2.10 R",
      "MAE：-0.30 R",
      "等待進場 bars_to_entry：1 根",
      "持有 bars_held：1 根",
      "結果確定於 label_end_time：2026-12-25 15:00 UTC",
      "判定依據 resolution：單根 K 線",
      "切分 split：訓練 Train",
      "樣本權重 sample_weight：1",
    ]);
  });

  test("says no when the stop was reached before the target", () => {
    const label = LONG_SETUP.label;
    const lost = {
      ...LONG_SETUP,
      label: label === null ? null : { ...label, outcome: "sl_first" as const, is_win: false },
    };

    const facts = lines(listHindsightFacts(lost, oneDecimal));

    expect(facts).toContain("結果 outcome：先到停損 SL first");
    expect(facts).toContain("停利 is_win：否");
  });

  test("leaves out what never happened and adds the notes", () => {
    expect(lines(listHindsightFacts(UNFILLED_SETUP, oneDecimal))).toEqual([
      "結果 outcome：未成交取消 Cancelled",
      "結果確定於 label_end_time：2026-12-25 15:00 UTC",
      "判定依據 resolution：沒有成交",
      "切分 split：驗證 Validation",
      "樣本權重 sample_weight：1",
      "補充說明 notes：到期前價格沒有回到進場區域",
    ]);
  });

  test("includes the invalidation, which also happened after the setup formed", () => {
    expect(lines(listHindsightFacts(OPEN_SETUP, oneDecimal))).toEqual([
      "結果 outcome：結果未知 Incomplete",
      "判定依據 resolution：資料不足",
      "樣本權重 sample_weight：1",
      "失效時間 invalidated_at：2026-12-25 15:00 UTC",
      "失效原因 invalidation_reason：entry_zone_invalidated",
    ]);
  });

  test("has nothing to say about a setup without a label that was never invalidated", () => {
    expect(listHindsightFacts({ ...LONG_SETUP, label: null }, oneDecimal)).toEqual([]);
  });
});
