import { describe, expect, test } from "vitest";

import { PAPER_TRADES, RAW_WAIT_SIGNAL_DETAIL, SIGNAL_DETAIL } from "@/test/paperFixtures";
import { paperSignalDetailSchema } from "@/types/paperTrading";

import {
  listCheckRows,
  listFeatureFacts,
  listPaperPlanFacts,
  listSignalFacts,
} from "./paperTradeFacts";

const TRADE = PAPER_TRADES[0]!;
const WAIT_SIGNAL = paperSignalDetailSchema.parse(RAW_WAIT_SIGNAL_DETAIL);

function valueOf(facts: readonly { label: string; value: string }[], label: string) {
  return facts.find((fact) => fact.label === label)?.value;
}

describe("listPaperPlanFacts", () => {
  test("shows the size the trade was opened with, not the zero left after the exit", () => {
    const facts = listPaperPlanFacts(TRADE);

    expect(TRADE.contracts).toBe(0);
    expect(valueOf(facts, "口數")).toBe("62.16");
  });

  test("shows only the stop the trade was entered with", () => {
    const facts = listPaperPlanFacts({ ...TRADE, initial_stop_loss: 3270, stop_loss: 3270 });

    expect(valueOf(facts, "進場時的停損")).toBe("3,270");
    expect(facts.map((fact) => fact.label).filter((label) => label.includes("停損"))).toEqual([
      "進場時的停損",
    ]);
  });

  test("never presents a stop as the last one before the exit, which the backend does not keep", () => {
    const labels = listPaperPlanFacts(TRADE).map((fact) => fact.label);

    expect(labels).not.toContain("最後的停損");
    expect(labels).not.toContain("一開始的停損");
  });

  test("keeps every name unique so the list can be rendered", () => {
    const labels = listPaperPlanFacts(TRADE).map((fact) => fact.label);

    expect(new Set(labels).size).toBe(labels.length);
  });
});

describe("listSignalFacts", () => {
  test("lists the decision and the size of the order that was sent", () => {
    const facts = listSignalFacts(SIGNAL_DETAIL);

    expect(valueOf(facts, "決定")).toBe("買進 Buy");
    expect(valueOf(facts, "規則引擎的判定 setup_status")).toBe("valid");
    expect(valueOf(facts, "Setup 成立時間")).toBe("2026-01-15 19:15 UTC");
    expect(valueOf(facts, "口數")).toBe("62.16");
    expect(valueOf(facts, "保證金")).toBe("6,811.72");
    expect(valueOf(facts, "打到停損的虧損（含預估成本）")).toBe("88.95");
    expect(valueOf(facts, "模型分數")).toBe("—");
    expect(valueOf(facts, "給分的模型")).toBe("—");
  });

  test("gives the reason and no size for a setup that was not traded", () => {
    const facts = listSignalFacts(WAIT_SIGNAL);

    expect(valueOf(facts, "決定")).toBe("等待 Wait：風險限制：同時持有的部位達到上限");
    expect(valueOf(facts, "口數")).toBe("—");
    expect(valueOf(facts, "名目金額")).toBe("—");
    expect(valueOf(facts, "風險預算")).toBe("—");
  });

  test("shows the score, the threshold and the model that scored it", () => {
    const facts = listSignalFacts({
      ...WAIT_SIGNAL,
      score: 0.4312,
      threshold: 0.55,
      scored_by: "win-lgbm",
    });

    expect(valueOf(facts, "模型分數")).toBe("0.4312");
    expect(valueOf(facts, "分數門檻")).toBe("0.5500");
    expect(valueOf(facts, "給分的模型")).toBe("win-lgbm");
  });
});

describe("listCheckRows", () => {
  test("lists each check in the order the backend recorded it", () => {
    expect(listCheckRows(SIGNAL_DETAIL.checks)).toEqual([
      {
        key: "setup_rules-0",
        name: "規則引擎的判定",
        passed: true,
        detail: "規則引擎判定 Setup 成立",
        scope: null,
      },
      {
        key: "risk_reward-1",
        name: "風險報酬比",
        passed: true,
        detail: "風險報酬比 2.00 ≥ 1.50",
        scope: null,
      },
    ]);
  });

  test("keeps the scope of a risk limit and whether it failed", () => {
    expect(listCheckRows(WAIT_SIGNAL.risk_checks)).toEqual([
      {
        key: "max_open_positions-0",
        name: "同時持有的部位上限",
        passed: false,
        detail: "持有 3 個部位，上限 3",
        scope: "account",
      },
    ]);
  });

  test("shows what is there when a stored check is missing fields", () => {
    const [check] = paperSignalDetailSchema.parse({ ...RAW_WAIT_SIGNAL_DETAIL, checks: [{}] }).checks;

    expect(listCheckRows([check!])).toEqual([
      { key: "-0", name: "—", passed: null, detail: null, scope: null },
    ]);
  });
});

describe("listFeatureFacts", () => {
  test("lists the features the model saw, as recorded", () => {
    expect(listFeatureFacts(SIGNAL_DETAIL.features)).toEqual([
      { label: "atr_pct", value: "0.3027" },
      { label: "htf_bias", value: "bullish" },
      { label: "session_ny_pm", value: "是" },
      { label: "missing_feature", value: "—" },
    ]);
  });

  test("is empty when no features were recorded", () => {
    expect(listFeatureFacts(WAIT_SIGNAL.features)).toEqual([]);
  });
});
