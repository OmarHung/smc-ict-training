import { describe, expect, test } from "vitest";

import { BACKTEST_OPTIONS, GROUP_METRICS, IN_SAMPLE_RESULT } from "@/test/backtestFixtures";

import {
  describeBacktestStage,
  describeDecision,
  describeDecisionReason,
  describeDimension,
  describeEntryOrder,
  describeEntryOrderPurpose,
  describeExitReason,
  describeFillKind,
  describeFillRule,
  describeGroupKey,
  describeOrderOutcome,
  describeOverallVerdict,
  describeSession,
  describeSizingMethod,
  describeTrend,
  describeVerdict,
  describeVolatility,
  EXIT_REASONS,
  NO_OVERALL_VERDICT,
} from "./backtestLabels";

const UNKNOWN_CODE = "something_new";

describe("codes the backend may add later", () => {
  test.each([
    ["describeBacktestStage", describeBacktestStage],
    ["describeEntryOrder", describeEntryOrder],
    ["describeFillRule", describeFillRule],
    ["describeSizingMethod", describeSizingMethod],
    ["describeExitReason", describeExitReason],
    ["describeFillKind", describeFillKind],
    ["describeOrderOutcome", describeOrderOutcome],
    ["describeTrend", describeTrend],
    ["describeVolatility", describeVolatility],
    ["describeSession", describeSession],
    ["describeDimension", describeDimension],
    ["describeDecision", describeDecision],
    ["describeDecisionReason", describeDecisionReason],
  ])("%s shows a code it does not know as it is", (_name, describeCode) => {
    expect(describeCode(UNKNOWN_CODE)).toBe(UNKNOWN_CODE);
  });
});

describe("describeBacktestStage", () => {
  test.each([
    ["loading", "讀取資料 Loading"],
    ["detecting", "偵測 Setup Detecting"],
    ["simulating", "撮合交易 Simulating"],
    ["saving", "儲存結果 Saving"],
  ])("names the %s stage", (stage, expected) => {
    expect(describeBacktestStage(stage)).toBe(expected);
  });
});

describe("entry orders and fill rules", () => {
  test("names every entry order the backend offers and says how it is placed", () => {
    for (const order of BACKTEST_OPTIONS.entry_orders) {
      expect(describeEntryOrder(order)).not.toBe(order);
      expect(describeEntryOrderPurpose(order)).not.toBeNull();
    }
  });

  test("has no explanation for an entry order it does not know", () => {
    expect(describeEntryOrderPurpose(UNKNOWN_CODE)).toBeNull();
  });

  test("names every fill rule the backend offers", () => {
    expect(BACKTEST_OPTIONS.fill_rules.map(describeFillRule)).toEqual([
      "碰到就算 Touch",
      "價格要越過 Through",
    ]);
  });

  test("names the way the position size is worked out", () => {
    expect(describeSizingMethod("fixed_fractional")).toBe("每筆風險占權益的固定比例");
  });
});

describe("exit reasons and fills", () => {
  test("offers every exit reason of the backend as a filter", () => {
    expect(EXIT_REASONS).toEqual([
      "stop_loss",
      "break_even_stop",
      "trailing_stop",
      "take_profit",
      "partial_target",
      "time_limit",
      "end_of_backtest",
    ]);
  });

  test("names an exit reason", () => {
    expect(describeExitReason("take_profit")).toBe("停利 Take profit");
  });

  test("names a fill by what it did: the entry, or one kind of exit", () => {
    expect(describeFillKind("entry")).toBe("進場 Entry");
    expect(describeFillKind("stop_loss")).toBe("停損 Stop loss");
  });

  test("names an entry order cancelled because an account-level risk limit was hit", () => {
    expect(describeOrderOutcome("risk_limit")).toBe("風險限制成立，掛單取消");
  });

  test("names every order outcome in the real report", () => {
    const outcomes = Object.keys(IN_SAMPLE_RESULT.metrics.orders ?? {});

    expect(outcomes.length).toBeGreaterThan(0);
    for (const outcome of outcomes) {
      expect(describeOrderOutcome(outcome)).not.toBe(outcome);
    }
  });
});

describe("describeDecisionReason", () => {
  test("names the check or the risk limit that stopped an order", () => {
    expect(describeDecisionReason("model_filter")).toBe("模型分數沒有達到門檻");
    expect(describeDecisionReason("max_daily_loss")).toBe("當日虧損達到上限");
  });
});

describe("describeDecision", () => {
  test("names an order that was placed by its action alone", () => {
    expect(describeDecision("buy")).toBe("買進 Buy");
    expect(describeDecision("sell")).toBe("賣出 Sell");
  });

  test("adds the check that stopped the order", () => {
    expect(describeDecision("reject:model_filter")).toBe("拒絕 Reject：模型分數沒有達到門檻");
  });

  test("adds which risk limit was hit", () => {
    expect(describeDecision("wait:risk_limits:correlated_risk")).toBe(
      "等待 Wait：風險限制：相關商品同方向的風險達到上限",
    );
  });

  test("keeps a part it does not know as the code", () => {
    expect(describeDecision(`wait:${UNKNOWN_CODE}`)).toBe(`等待 Wait：${UNKNOWN_CODE}`);
  });

  test("translates every part of every decision in the real report", () => {
    const decisions = Object.keys(IN_SAMPLE_RESULT.metrics.decisions ?? {});

    expect(decisions.length).toBeGreaterThan(0);
    for (const decision of decisions) {
      const label = describeDecision(decision);

      for (const code of decision.split(":")) {
        expect(label).not.toContain(code);
      }
    }
  });
});

describe("group metrics", () => {
  test("names every dimension the backend offers", () => {
    for (const dimension of BACKTEST_OPTIONS.dimensions) {
      expect(describeDimension(dimension)).not.toBe(dimension);
    }
  });

  test.each([
    ["overall", "all", "全部交易"],
    ["direction", "long", "做多 Long"],
    ["session", "none", "不在任何時段"],
    ["session", "london_killzone", "london_killzone"],
    ["trend", "sideway", "盤整 Sideway"],
    ["volatility", "high_volatility", "高波動 High"],
    ["exit_reason", "time_limit", "持有到期 Time limit"],
  ])("names the %s group %s", (dimension, key, expected) => {
    expect(describeGroupKey(dimension, key)).toBe(expected);
  });

  test("shows symbols, definitions and months as they are", () => {
    expect(describeGroupKey("symbol", "BTC-USDT-SWAP")).toBe("BTC-USDT-SWAP");
    expect(describeGroupKey("definition", "silver_bullet_5m")).toBe("silver_bullet_5m");
    expect(describeGroupKey("month", "2026-03")).toBe("2026-03");
  });

  test("shows the group of a dimension it does not know as it is", () => {
    expect(describeGroupKey(UNKNOWN_CODE, "x")).toBe("x");
  });

  test("names the trend and volatility of every group in the real response", () => {
    const regimes = GROUP_METRICS.filter(
      (group) => group.dimension === "trend" || group.dimension === "volatility",
    );

    expect(regimes.length).toBeGreaterThan(0);
    for (const group of regimes) {
      expect(describeGroupKey(group.dimension, group.key)).not.toBe(group.key);
    }
  });
});

describe("describeVerdict", () => {
  test("is green only when the backend found an improvement out of sample", () => {
    expect(describeVerdict("improved")).toEqual({ label: "樣本外有改善", tone: "positive" });
  });

  test("is red when the backend found the filter made things worse out of sample", () => {
    expect(describeVerdict("worse")).toEqual({ label: "樣本外變差", tone: "negative" });
  });

  test("says no difference can be seen, in amber, when the interval crosses zero", () => {
    expect(describeVerdict("inconclusive")).toEqual({ label: "看不出差別", tone: "warning" });
  });

  test("draws no conclusion from too little data", () => {
    expect(describeVerdict("insufficient_data")).toEqual({
      label: "資料不足，不下結論",
      tone: "muted",
    });
  });

  test("shows a verdict it does not know as the code, never as good news", () => {
    expect(describeVerdict(UNKNOWN_CODE)).toEqual({ label: UNKNOWN_CODE, tone: "muted" });
  });
});

describe("describeOverallVerdict", () => {
  test("says the whole period includes in-sample trades when the backend gives no verdict", () => {
    expect(describeOverallVerdict(null)).toEqual(NO_OVERALL_VERDICT);
    expect(NO_OVERALL_VERDICT).toEqual({ label: "包含樣本內，不下結論", tone: "muted" });
  });

  test("says the boundary is unknown when the backend could not tell the periods apart", () => {
    expect(describeOverallVerdict(null, { isBoundaryKnown: false })).toEqual({
      label: "不知道樣本外界線，不下結論",
      tone: "muted",
    });
  });

  test("uses the backend's verdict when the whole period is out of sample", () => {
    expect(describeOverallVerdict("inconclusive")).toEqual(describeVerdict("inconclusive"));
  });
});
