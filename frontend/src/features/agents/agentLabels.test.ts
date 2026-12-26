import { describe, expect, test } from "vitest";

import { describeDisabledSources, describeReason, presentOutcome } from "./agentLabels";
import { listPayloadFacts, listPayloadLists, listPayloadStatements } from "./payloadFacts";
import { countOutcomes, shortDigest } from "./recordFacts";

describe("agentLabels", () => {
  test("shows an unknown code as it is instead of nothing", () => {
    expect(presentOutcome("brand_new")).toEqual({ label: "brand_new", tone: "muted" });
    expect(describeReason("brand_new")).toBe("brand_new");
  });

  test("tells apart the rules, a failed role and the decision itself", () => {
    expect(describeReason("rules:risk_reward")).toMatch(/^規則擋下，沒有問 LLM：/);
    expect(describeReason("critic:TIMEOUT")).toBe("反證 Critic 失敗：TIMEOUT");
    expect(describeReason("agent_wait")).toBe("Agent 決定等待");
  });

  test("names the sources that were turned off", () => {
    expect(describeDisabledSources([])).toBe("全部開著");
    expect(describeDisabledSources(["knowledge", "memory"])).toBe("關掉知識庫、交易記憶");
  });
});

describe("payloadFacts", () => {
  const payload = {
    decision: "WAIT",
    verdict: 3,
    warnings: ["低流動性", 5],
    limitations: [],
    objections: [{ description: "成本太高" }, { severity: "major" }, null],
    hypotheses: [{ thesis: "續漲", direction: "long" }],
  };

  test("keeps only the values it can read", () => {
    expect(listPayloadFacts(payload)).toEqual([{ label: "決策", value: "WAIT" }]);
    expect(listPayloadLists(payload)).toEqual([{ title: "提醒", items: ["低流動性"] }]);
  });

  test("takes the main sentence out of each statement", () => {
    expect(listPayloadStatements(payload)).toEqual([
      { title: "異議", items: ["成本太高"] },
      { title: "假設", items: ["續漲（long）"] },
    ]);
  });
});

describe("recordFacts", () => {
  test("handles a record that has not started", () => {
    expect(shortDigest(null)).toBe("—");
    expect(countOutcomes(null)).toEqual([]);
  });
});
