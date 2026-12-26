import { describe, expect, test } from "vitest";

import { EXPECTED_R_VARIANT } from "@/test/backtestFixtures";

import {
  buildTradeQuery,
  EMPTY_TRADE_FILTERS,
  hasActiveTradeFilters,
  TRADE_OUTCOMES,
  TRADE_PAGE_SIZE,
  type TradeFilterValues,
} from "./tradeQuery";

const EVERY_FILTER: TradeFilterValues = {
  symbol: "BTC-USDT-SWAP",
  direction: "short",
  definition: "silver_bullet_5m",
  exitReason: "stop_loss",
  outcome: "loss",
};

describe("buildTradeQuery", () => {
  test("asks for one page of the strategy and nothing else when no filter is set", () => {
    const query = buildTradeQuery("rule", EMPTY_TRADE_FILTERS, 0);

    expect(query).toEqual({ variant: "rule", limit: TRADE_PAGE_SIZE, offset: 0 });
    expect(TRADE_PAGE_SIZE).toBe(25);
  });

  test("carries every filter that was chosen", () => {
    const query = buildTradeQuery(EXPECTED_R_VARIANT, EVERY_FILTER, 50);

    expect(query).toEqual({
      variant: EXPECTED_R_VARIANT,
      limit: 25,
      offset: 50,
      symbol: "BTC-USDT-SWAP",
      direction: "short",
      definition: "silver_bullet_5m",
      exitReason: "stop_loss",
      outcome: "loss",
    });
  });

  test.each([
    ["symbol", { symbol: "ETH-USDT-SWAP" }],
    ["direction", { direction: "long" }],
    ["definition", { definition: "ote_entry_1h" }],
    ["exitReason", { exitReason: "take_profit" }],
    ["outcome", { outcome: "win" }],
  ] as const)("sends only the %s filter when it is the only one set", (name, patch) => {
    const query = buildTradeQuery("rule", { ...EMPTY_TRADE_FILTERS, ...patch }, 0);

    expect(Object.keys(query).sort()).toEqual(["limit", name, "offset", "variant"].sort());
    expect(query).toMatchObject(patch);
  });
});

describe("hasActiveTradeFilters", () => {
  test("is false while nothing is filtered", () => {
    expect(hasActiveTradeFilters(EMPTY_TRADE_FILTERS)).toBe(false);
  });

  test.each(Object.entries(EVERY_FILTER))("is true once %s is set", (name, value) => {
    expect(hasActiveTradeFilters({ ...EMPTY_TRADE_FILTERS, [name]: value })).toBe(true);
  });
});

describe("TRADE_OUTCOMES", () => {
  test("offers the two outcomes the backend can filter on", () => {
    expect(TRADE_OUTCOMES).toEqual(["win", "loss"]);
  });
});
