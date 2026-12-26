import { describe, expect, test } from "vitest";

import {
  findActiveHref,
  isActivePath,
  MODULE_ROUTES,
  NAV_ITEMS,
  NAV_SECTIONS,
} from "./navigation";

describe("isActivePath", () => {
  test("matches the home page only on an exact path", () => {
    expect(isActivePath("/", "/")).toBe(true);
    expect(isActivePath("/backtests", "/")).toBe(false);
  });

  test("matches a section and the pages beneath it", () => {
    expect(isActivePath("/backtests", "/backtests")).toBe(true);
    expect(isActivePath("/backtests/42", "/backtests")).toBe(true);
  });

  test("does not match a different section with the same prefix", () => {
    expect(isActivePath("/backtests-archive", "/backtests")).toBe(false);
  });

  test("matches nothing while the pathname is unknown", () => {
    expect(isActivePath(null, "/")).toBe(false);
  });
});

describe("findActiveHref", () => {
  const HREFS = ["/", "/market", "/market/chart"];

  test.each([
    ["/", "/"],
    ["/market", "/market"],
    ["/market/chart", "/market/chart"],
  ])("picks the page that is open for %s", (pathname, expected) => {
    expect(findActiveHref(pathname, HREFS)).toBe(expected);
  });

  test("picks the most specific page when a path sits under two of them", () => {
    expect(findActiveHref("/market/chart", ["/market/chart", "/market"])).toBe("/market/chart");
  });

  test("keeps the section active on a page beneath it that has no entry of its own", () => {
    expect(findActiveHref("/market/unknown", HREFS)).toBe("/market");
  });

  test.each([
    ["another page is open", "/backtests"],
    ["the path is not known yet", null],
  ])("picks nothing when %s", (_label, pathname) => {
    expect(findActiveHref(pathname, HREFS)).toBeNull();
  });
});

describe("navigation config", () => {
  test("groups the market data pages under their own section", () => {
    const market = NAV_SECTIONS.find((section) => section.title === "市場資料 Market Data");

    expect(market?.items.map(({ href, label }) => [href, label])).toEqual([
      ["/market", "資料收集 Collection"],
      ["/market/chart", "K 線圖 Chart"],
    ]);
  });

  test("lists the analysis page under the rule engine section", () => {
    const rules = NAV_SECTIONS.find((section) => section.title === "規則引擎 Rule Engine");

    expect(rules?.items.map(({ href, label }) => [href, label])).toEqual([
      ["/analysis", "SMC / ICT 分析 Analysis"],
    ]);
  });

  test("lists the datasets page under the training data section", () => {
    const training = NAV_SECTIONS.find((section) => section.title === "訓練資料 Training Data");

    expect(training?.items.map(({ href, label }) => [href, label])).toEqual([
      ["/datasets", "資料集 Datasets"],
    ]);
  });

  test("lists the training page under the model training section", () => {
    const models = NAV_SECTIONS.find((section) => section.title === "模型訓練 Model Training");

    expect(models?.items.map(({ href, label }) => [href, label])).toEqual([
      ["/training", "訓練與模型 Models"],
    ]);
  });

  test("lists the backtests page under the backtesting section", () => {
    const backtesting = NAV_SECTIONS.find((section) => section.title === "回測 Backtesting");

    expect(backtesting?.items.map(({ href, label }) => [href, label])).toEqual([
      ["/backtests", "回測與績效 Backtests"],
    ]);
  });

  test("lists the paper trading page under the paper trading section", () => {
    const paper = NAV_SECTIONS.find((section) => section.title === "模擬交易 Paper Trading");

    expect(paper?.items.map(({ href, label }) => [href, label])).toEqual([
      ["/paper-trading", "模擬交易帳戶 Paper Trading"],
    ]);
  });

  test("lists the LLM pages under their own section", () => {
    const llm = NAV_SECTIONS.find((section) => section.title === "LLM 輔助 LLM Agents");

    expect(llm?.items.map(({ href }) => href)).toEqual([
      "/agents/observations",
      "/agents/reviews",
      "/agents/evaluations",
      "/knowledge",
      "/memory",
    ]);
    expect(llm?.items.map(({ href }) => href)).toContain(MODULE_ROUTES.llm_agents);
  });

  test("lists every page exactly once", () => {
    const hrefs = NAV_ITEMS.map((item) => item.href);

    expect(hrefs).toEqual([
      "/",
      "/monitoring",
      "/market",
      "/market/chart",
      "/analysis",
      "/datasets",
      "/training",
      "/research",
      "/backtests",
      "/paper-trading",
      "/agents/observations",
      "/agents/reviews",
      "/agents/evaluations",
      "/knowledge",
      "/memory",
    ]);
    expect(new Set(hrefs).size).toBe(hrefs.length);
  });

  test("sends the market data module to the collection page", () => {
    expect(MODULE_ROUTES.market_data).toBe("/market");
    expect(NAV_ITEMS.map((item) => item.href)).toContain(MODULE_ROUTES.market_data);
  });

  test("sends the rule engine module to the analysis page", () => {
    expect(MODULE_ROUTES.smc_ict_rules).toBe("/analysis");
    expect(NAV_ITEMS.map((item) => item.href)).toContain(MODULE_ROUTES.smc_ict_rules);
  });

  test("sends the setup and dataset module to the datasets page", () => {
    expect(MODULE_ROUTES.setup_dataset).toBe("/datasets");
    expect(NAV_ITEMS.map((item) => item.href)).toContain(MODULE_ROUTES.setup_dataset);
  });

  test("sends the model training module to the training page", () => {
    expect(MODULE_ROUTES.ml_training).toBe("/training");
    expect(NAV_ITEMS.map((item) => item.href)).toContain(MODULE_ROUTES.ml_training);
  });

  test("sends the backtesting module to the backtests page", () => {
    expect(MODULE_ROUTES.backtesting).toBe("/backtests");
    expect(NAV_ITEMS.map((item) => item.href)).toContain(MODULE_ROUTES.backtesting);
  });

  test("sends the paper trading module to the paper trading page", () => {
    expect(MODULE_ROUTES.paper_trading).toBe("/paper-trading");
    expect(NAV_ITEMS.map((item) => item.href)).toContain(MODULE_ROUTES.paper_trading);
  });
});
