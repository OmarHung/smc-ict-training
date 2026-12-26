import { describe, expect, test } from "vitest";

import {
  describeBlockReason,
  describeCheckName,
  describeOrderType,
  describePaperExitReason,
  describePaperOrderStatus,
  describeSignalAction,
  describeSignalDecision,
  describeStopReason,
  describeTransactionKind,
  SIGNAL_ACTIONS,
} from "./paperLabels";

const UNKNOWN_CODE = "something_new";

describe("codes the backend may add later", () => {
  test.each([
    ["describeStopReason", describeStopReason],
    ["describePaperExitReason", describePaperExitReason],
    ["describeTransactionKind", describeTransactionKind],
    ["describePaperOrderStatus", describePaperOrderStatus],
    ["describeOrderType", describeOrderType],
    ["describeSignalAction", describeSignalAction],
    ["describeCheckName", describeCheckName],
    ["describeBlockReason", describeBlockReason],
  ])("%s shows a code it does not know as it is", (_name, describeCode) => {
    expect(describeCode(UNKNOWN_CODE)).toBe(UNKNOWN_CODE);
  });
});

describe("describeStopReason", () => {
  test.each([
    ["requested", "使用者停止"],
    ["expired", "到期自動停止"],
    ["depleted", "權益歸零"],
  ])("names %s", (code, label) => {
    expect(describeStopReason(code)).toBe(label);
  });
});

describe("describePaperExitReason", () => {
  test("names the forced close when paper trading stops", () => {
    expect(describePaperExitReason("session_end")).toBe("模擬交易停止時平倉 Session end");
  });

  test("uses the same names as backtests for ordinary exits", () => {
    expect(describePaperExitReason("take_profit")).toBe("停利 Take profit");
  });

  test("never calls an exit the end of a backtest", () => {
    expect(describePaperExitReason("end_of_backtest")).toBe("模擬交易結束 End of backtest");
  });
});

describe("describeTransactionKind", () => {
  test("names a funding settlement, which backtests' fills do not have", () => {
    expect(describeTransactionKind("funding")).toBe("資金費率結算 Funding");
  });

  test("names entries and exits like backtests do", () => {
    expect(describeTransactionKind("entry")).toBe("進場 Entry");
    expect(describeTransactionKind("partial_target")).toBe("分批停利 Partial target");
  });
});

describe("describePaperOrderStatus", () => {
  test.each([
    ["pending", "等待成交"],
    ["cancelled", "已取消"],
    ["session_end", "模擬交易停止時取消"],
    ["filled", "成交"],
    ["end_of_backtest", "模擬交易結束時還沒有成交"],
  ])("names %s", (code, label) => {
    expect(describePaperOrderStatus(code)).toBe(label);
  });
});

describe("describeOrderType", () => {
  test("names the order type like the backtest form does", () => {
    expect(describeOrderType("limit")).toContain("限價");
  });
});

describe("describeSignalDecision", () => {
  test("is just the action when an order was sent", () => {
    expect(describeSignalDecision({ action: "buy", reason: null })).toBe("買進 Buy");
  });

  test("adds the check that failed", () => {
    expect(describeSignalDecision({ action: "reject", reason: "model_filter" })).toBe(
      "拒絕 Reject：模型分數沒有達到門檻",
    );
  });

  test("adds which risk limit made it wait", () => {
    expect(
      describeSignalDecision({ action: "wait", reason: "risk_limits:max_open_positions" }),
    ).toBe("等待 Wait：風險限制：同時持有的部位達到上限");
  });
});

describe("SIGNAL_ACTIONS", () => {
  test("offers the four decisions the backend can filter by", () => {
    expect(SIGNAL_ACTIONS).toEqual(["buy", "sell", "wait", "reject"]);
    expect(SIGNAL_ACTIONS.map(describeSignalAction)).toEqual([
      "買進 Buy",
      "賣出 Sell",
      "等待 Wait",
      "拒絕 Reject",
    ]);
  });
});

describe("describeCheckName", () => {
  test.each([
    ["setup_rules", "規則引擎的判定"],
    ["market_conditions", "方向 / 時段 / 市場狀態的篩選"],
    ["risk_reward", "風險報酬比"],
    ["stop_loss", "停損距離"],
    ["model_filter", "模型分數門檻"],
    ["position_size", "部位大小"],
    ["risk_limits", "風險限制"],
    ["max_leverage", "槓桿上限"],
    ["max_daily_loss", "當日虧損上限"],
    ["max_drawdown", "回撤上限"],
    ["max_open_positions", "同時持有的部位上限"],
    ["max_total_exposure", "總曝險上限"],
    ["symbol_exposure", "同一個標的的部位與掛單"],
    ["consecutive_losses", "連續虧損後的冷卻"],
    ["correlated_risk", "相關商品同方向的風險上限"],
  ])("says what %s checks without implying whether it passed", (code, label) => {
    expect(describeCheckName(code)).toBe(label);
  });

  test("never names a check by the reason it would fail", () => {
    expect(describeCheckName("risk_reward")).not.toContain("不足");
    expect(describeCheckName("max_open_positions")).not.toContain("達到");
  });
});

describe("describeBlockReason", () => {
  test("says which limit is keeping the account from opening positions", () => {
    expect(describeBlockReason("max_daily_loss")).toBe("當日虧損達到上限");
    expect(describeBlockReason("consecutive_losses")).toBe("連續虧損後的冷卻期");
  });
});
