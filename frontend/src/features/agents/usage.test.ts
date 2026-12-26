import { describe, expect, test } from "vitest";

import {
  describeEstimate,
  describeModel,
  describeTokenLimit,
  estimateCost,
  formatSeconds,
  formatUsd,
  listUsageFacts,
  totalTokens,
} from "./usage";

const RECORD = {
  provider: "anthropic",
  model: "claude-opus-5-6",
  effort: "medium",
  is_simulated: false,
  pipeline: "single_agent",
  status: "succeeded",
  setup_count: 3,
  input_tokens: 80,
  output_tokens: 10,
  cache_read_tokens: 6,
  cache_write_tokens: 4,
  estimated_cost_usd: 0.9,
};
const TARGET = { model: RECORD.model, pipeline: "single_agent", tokenLimit: 1_000 };

describe("estimateCost", () => {
  test("averages the finished records of the same model and pipeline", () => {
    const estimate = estimateCost([RECORD, { ...RECORD, estimated_cost_usd: 2.7 }], TARGET);

    expect(estimate.perSetup).toBeCloseTo(0.6);
    expect(estimate.atTokenLimit).toBeCloseTo(18);
  });

  test.each([
    ["has no known number of setups", { setup_count: null }],
    ["failed half way", { status: "failed" }],
    ["used another pipeline", { pipeline: "multi_agent" }],
  ])("leaves a record out of the average per setup when it %s", (_, patch) => {
    expect(estimateCost([RECORD, { ...RECORD, ...patch }], TARGET).perSetup).toBeCloseTo(0.3);
  });

  test.each([
    ["another model", { model: "other" }],
    ["the offline provider", { is_simulated: true }],
    ["no price", { estimated_cost_usd: null }],
  ])("has nothing to go by when the records are of %s", (_, patch) => {
    const estimate = estimateCost([{ ...RECORD, ...patch }], TARGET);

    expect(estimate).toEqual({ atTokenLimit: null, perSetup: null });
    expect(describeEstimate(estimate)).toContain("還沒有同一個模型的費用紀錄");
  });
});

describe("wording", () => {
  test("adds up every kind of token", () => {
    expect(totalTokens(RECORD)).toBe(100);
    expect(listUsageFacts(RECORD, 1_000)[1].value).toBe("100 / 1,000");
  });

  test("shows a dash when there is no value", () => {
    expect(formatUsd(null)).toBe("—");
    expect(formatSeconds(null)).toBe("—");
  });

  test("never calls the offline provider an LLM", () => {
    expect(describeModel(RECORD)).toBe("claude-opus-5-6 · medium");
    expect(describeModel({ ...RECORD, effort: null })).toBe("claude-opus-5-6");
    expect(describeModel({ ...RECORD, is_simulated: true })).toContain("不是 LLM");
  });

  test("writes large token limits in millions", () => {
    expect(describeTokenLimit(3_000_000)).toBe("3,000,000（3 百萬）");
    expect(describeTokenLimit(5_000)).toBe("5,000");
  });
});
