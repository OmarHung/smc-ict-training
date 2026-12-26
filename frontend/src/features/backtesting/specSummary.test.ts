import { describe, expect, test } from "vitest";

import type { Fact } from "@/components/FactList";
import {
  EXPECTED_R_MODEL_ID,
  FAILED_DETAIL,
  IN_SAMPLE_DETAIL,
  LGBM_MODEL_ID,
  OUT_OF_SAMPLE_DETAIL,
  PENDING_DETAIL,
  RULE_DETAIL,
  RUNNING_JOB,
} from "@/test/backtestFixtures";
import {
  backtestSourceDataSchema,
  backtestSpecSchema,
  type BacktestSourceData,
  type BacktestSpec,
} from "@/types/backtest";

import {
  describeDefinitions,
  describeJobStatus,
  listAccountFacts,
  listAiFilterFacts,
  listExecutionFacts,
  listFundingRows,
  listJobFacts,
  listRiskFacts,
  listSourceFacts,
  listSourceSeries,
  listVersionFacts,
} from "./specSummary";

/** 後端什麼都沒有記錄的設定：每一段都是 null。 */
const EMPTY_SPEC: BacktestSpec = backtestSpecSchema.parse({});
const EMPTY_SOURCE: BacktestSourceData = backtestSourceDataSchema.parse({});

function sourceOf(detail: typeof RULE_DETAIL): BacktestSourceData {
  if (detail.source_data === null) {
    throw new Error("樣本沒有資料來源");
  }
  return detail.source_data;
}

function valuesOf(facts: readonly Fact[]): Record<string, string> {
  return Object.fromEntries(facts.map((fact) => [fact.label, fact.value]));
}

function allValues(facts: readonly Fact[]): string[] {
  return facts.map((fact) => fact.value);
}

describe("describeJobStatus", () => {
  test("is just the status when the job has no stage", () => {
    expect(describeJobStatus(RULE_DETAIL)).toBe("完成");
    expect(describeJobStatus(PENDING_DETAIL)).toBe("等待中");
  });

  test("adds the stage a running job has reached", () => {
    expect(describeJobStatus(RUNNING_JOB)).toBe("執行中（階段：撮合交易 Simulating）");
  });

  test("adds the stage a failed job stopped at", () => {
    expect(describeJobStatus(FAILED_DETAIL)).toBe("失敗（階段：偵測 Setup Detecting）");
  });
});

describe("listJobFacts", () => {
  test("lists when the backtest ran, what it covered and how to recognise its settings", () => {
    expect(valuesOf(listJobFacts(RULE_DETAIL))).toEqual({
      狀態與階段: "完成",
      回測範圍: "2026-01-15 00:00 UTC → 2026-12-25 00:00 UTC",
      交易所: "okx",
      標的: "BTC-USDT-SWAP、ETH-USDT-SWAP",
      建立時間: "2026-12-26 04:22:41 UTC",
      開始時間: "2026-12-26 04:22:41 UTC",
      完成時間: "2026-12-26 04:23:05 UTC",
      嘗試次數: "1",
      建立者: "admin",
      "設定指紋 spec_fingerprint": "ccd0f60cbf92639f",
      "回測版本 backtest_version": "1.0.0",
      回測編號: "4a29195b-10bb-4fb4-a106-939f2b25c50f",
    });
  });

  test("shows a dash for the times a backtest that has not started does not have", () => {
    const facts = valuesOf(listJobFacts(PENDING_DETAIL));

    expect(facts.開始時間).toBe("—");
    expect(facts.完成時間).toBe("—");
    expect(facts.嘗試次數).toBe("0");
  });
});

describe("describeDefinitions", () => {
  test("names every setup definition with the timeframe it lives on", () => {
    expect(describeDefinitions(RULE_DETAIL.spec)).toBe(
      "breaker_retest_1h（1H）、judas_swing_15m（15m）、order_block_retest_1h（1H）、ote_entry_1h（1H）、silver_bullet_5m（5m）、sweep_mss_fvg_15m（15m）",
    );
  });

  test("keeps a definition whose name or timeframe was not recorded", () => {
    const spec: BacktestSpec = {
      ...EMPTY_SPEC,
      definitions: [
        { name: "custom_setup", timeframe: null, description: null },
        { name: null, timeframe: "5m", description: null },
      ],
    };

    expect(describeDefinitions(spec)).toBe("custom_setup、—（5m）");
  });

  test.each([
    ["the spec has no definitions section", EMPTY_SPEC],
    ["the list is empty", { ...EMPTY_SPEC, definitions: [] }],
  ])("is a dash when %s", (_label, spec) => {
    expect(describeDefinitions(spec)).toBe("—");
  });
});

describe("listExecutionFacts", () => {
  test("lists how orders were matched and what every fill cost", () => {
    expect(valuesOf(listExecutionFacts(RULE_DETAIL.spec))).toEqual({
      "Setup 定義 definitions": describeDefinitions(RULE_DETAIL.spec),
      "撮合時間框架 timeframe": "5m",
      "進場方式 entry_order": "限價單 Limit",
      "成交規則 fill_rule": "價格要越過 Through",
      "Maker 手續費 maker_fee_pct": "0.02%",
      "Taker 手續費 taker_fee_pct": "0.05%",
      "滑價 slippage_pct": "0.02%",
      "點差 spread_pct": "0.01%",
      "最長持有 K 線數 max_holding_bars": "96 根",
      "資金費率 apply_funding": "計入",
    });
  });

  test("says so when funding was left out of the backtest", () => {
    const execution = RULE_DETAIL.spec.execution;
    const spec: BacktestSpec = {
      ...RULE_DETAIL.spec,
      execution: execution === null ? null : { ...execution, apply_funding: false },
    };

    expect(valuesOf(listExecutionFacts(spec))["資金費率 apply_funding"]).toBe("不計入");
  });

  test("shows a fee exactly as it was set instead of rounding it", () => {
    const execution = RULE_DETAIL.spec.execution;
    const spec: BacktestSpec = {
      ...RULE_DETAIL.spec,
      execution: execution === null ? null : { ...execution, taker_fee_pct: 0.0455 },
    };

    expect(valuesOf(listExecutionFacts(spec))["Taker 手續費 taker_fee_pct"]).toBe("0.0455%");
  });

  test("shows a dash for every setting the stored spec does not have, never a default", () => {
    expect(allValues(listExecutionFacts(EMPTY_SPEC))).toEqual(Array(10).fill("—"));
  });
});

describe("listAccountFacts", () => {
  test("lists the starting equity, the leverage and how each position was sized", () => {
    expect(valuesOf(listAccountFacts(RULE_DETAIL.spec))).toEqual({
      "起始資金 initial_equity": "10,000.00",
      "槓桿 leverage": "3 倍",
      "部位大小的算法 sizing.method": "每筆風險占權益的固定比例",
      "每筆風險占權益 sizing.risk_pct": "1%",
      "每筆風險的金額 sizing.risk_amount": "—",
    });
  });

  test("shows a dash for every setting the stored spec does not have", () => {
    expect(allValues(listAccountFacts(EMPTY_SPEC))).toEqual(Array(5).fill("—"));
  });
});

describe("listRiskFacts", () => {
  test("lists every account-level limit the backtest ran under", () => {
    expect(valuesOf(listRiskFacts(RULE_DETAIL.spec))).toEqual({
      "槓桿上限 max_leverage": "5 倍",
      "每日虧損上限 max_daily_loss_pct": "3%",
      "最大回撤上限 max_drawdown_pct": "20%",
      "同時持有的部位上限 max_open_positions": "3 個",
      "總曝險上限 max_total_exposure_pct": "300%",
      "連續虧損上限 max_consecutive_losses": "4 筆",
      "連續虧損後的冷卻 consecutive_loss_cooldown_hours": "24 小時",
      "相關商品同方向的風險上限 max_correlated_risk_pct": "2%",
    });
  });

  test("says a limit was switched off when the spec stores null for it", () => {
    const risk = RULE_DETAIL.spec.risk;
    const spec: BacktestSpec = {
      ...RULE_DETAIL.spec,
      risk:
        risk === null
          ? null
          : { ...risk, max_daily_loss_pct: null, max_drawdown_pct: null, max_open_positions: null },
    };

    const facts = valuesOf(listRiskFacts(spec));

    expect(facts["每日虧損上限 max_daily_loss_pct"]).toBe("不限制");
    expect(facts["最大回撤上限 max_drawdown_pct"]).toBe("不限制");
    expect(facts["同時持有的部位上限 max_open_positions"]).toBe("不限制");
    expect(facts["總曝險上限 max_total_exposure_pct"]).toBe("300%");
  });

  test("shows a dash, not 'no limit', when the spec has no risk section at all", () => {
    expect(allValues(listRiskFacts(EMPTY_SPEC))).toEqual(Array(8).fill("—"));
  });
});

describe("listVersionFacts", () => {
  test("lists the warm-up and the module versions the backtest was created with", () => {
    expect(valuesOf(listVersionFacts(RULE_DETAIL.spec))).toEqual({
      "暖機天數 warmup_days": "90 天",
      "各模組的版本 versions": "rule 1.0.0 · setup 1.0.0 · feature 1.0.0 · backtest 1.0.0",
    });
  });

  test.each([
    ["nothing was recorded", EMPTY_SPEC],
    ["the versions are empty", { ...EMPTY_SPEC, versions: {} }],
  ])("shows dashes when %s", (_label, spec) => {
    expect(allValues(listVersionFacts(spec))).toEqual(["—", "—"]);
  });
});

describe("listAiFilterFacts", () => {
  test("is empty for a rule-only backtest", () => {
    expect(listAiFilterFacts(RULE_DETAIL.spec, RULE_DETAIL.results)).toEqual([]);
    expect(listAiFilterFacts(EMPTY_SPEC, [])).toEqual([]);
  });

  test("names each filter after the strategy it produced once the backtest has results", () => {
    const facts = listAiFilterFacts(IN_SAMPLE_DETAIL.spec, IN_SAMPLE_DETAIL.results);

    expect(facts.map((fact) => fact.label)).toEqual(["AI 過濾 1", "AI 過濾 2", "AI 過濾 3"]);
    expect(facts[0]?.value).toBe(
      `規則 + setup-outcome-lgbm v4（分數 ≥ 0.4） · 模型編號 ${LGBM_MODEL_ID}`,
    );
    expect(facts[2]?.value).toBe(
      `規則 + expected-r-lgbm v4（分數 ≥ 0） · 模型編號 ${EXPECTED_R_MODEL_ID}`,
    );
  });

  test("falls back to the model id and threshold while there is no matching strategy", () => {
    const facts = listAiFilterFacts(OUT_OF_SAMPLE_DETAIL.spec, []);

    expect(facts[0]?.value).toBe(`模型編號 ${LGBM_MODEL_ID}（分數 ≥ 0.3）`);
    expect(facts[2]?.value).toBe(`模型編號 ${EXPECTED_R_MODEL_ID}（分數 ≥ 0）`);
  });

  test("shows dashes for what a filter did not record", () => {
    const spec: BacktestSpec = {
      ...EMPTY_SPEC,
      ai_filters: [
        { model_id: null, threshold: 0.4 },
        { model_id: LGBM_MODEL_ID, threshold: null },
      ],
    };

    expect(allValues(listAiFilterFacts(spec, []))).toEqual([
      "—",
      `模型編號 ${LGBM_MODEL_ID}（分數 ≥ —）`,
    ]);
  });
});

describe("listSourceFacts", () => {
  test("lists the period that was read, where the warm-up began and the data checksum", () => {
    const facts = listSourceFacts(sourceOf(RULE_DETAIL), RULE_DETAIL.source_data_version);

    expect(valuesOf(facts)).toEqual({
      資料範圍: "2026-01-15 00:00 UTC → 2026-12-25 00:00 UTC",
      "暖機起點 warmup_start": "2025-10-17 00:00 UTC",
      "撮合時間框架 execution_timeframe": "5m",
      "資料檢查碼 source_data_version":
        "c22d57ce85148677a7e16e382f7af1ecca29d27e72f3839355e7ec9b3470d838",
    });
  });

  test("shows dashes for what the source did not record", () => {
    expect(allValues(listSourceFacts(EMPTY_SOURCE, null))).toEqual(["— → —", "—", "—", "—"]);
  });
});

describe("listSourceSeries", () => {
  test("has one row per symbol and timeframe, shortest timeframe first", () => {
    const rows = listSourceSeries(sourceOf(RULE_DETAIL));

    expect(rows.map((row) => row.key)).toEqual([
      "BTC-USDT-SWAP:5m",
      "BTC-USDT-SWAP:15m",
      "BTC-USDT-SWAP:1H",
      "BTC-USDT-SWAP:4H",
      "ETH-USDT-SWAP:5m",
      "ETH-USDT-SWAP:15m",
      "ETH-USDT-SWAP:1H",
      "ETH-USDT-SWAP:4H",
    ]);
  });

  test("keeps the bar counts and the first and last bar of each series", () => {
    const [first] = listSourceSeries(sourceOf(RULE_DETAIL));

    expect(first).toEqual({
      key: "BTC-USDT-SWAP:5m",
      symbol: "BTC-USDT-SWAP",
      timeframe: "5m",
      bars: 103104,
      missingBars: 0,
      firstBarTime: "2026-01-01T00:00:00+00:00",
      lastBarTime: "2026-12-24T23:55:00+00:00",
    });
  });

  test("is empty when the source recorded no symbols or no series", () => {
    const withoutSeries = backtestSourceDataSchema.parse({ symbols: { "BTC-USDT-SWAP": {} } });

    expect(listSourceSeries(EMPTY_SOURCE)).toEqual([]);
    expect(listSourceSeries(withoutSeries)).toEqual([]);
  });
});

describe("listFundingRows", () => {
  test("has one row per symbol with how many funding rates were read and over what period", () => {
    expect(listFundingRows(sourceOf(RULE_DETAIL))).toEqual([
      {
        symbol: "BTC-USDT-SWAP",
        count: 281,
        firstTime: "2026-09-22T16:00:00+00:00",
        lastTime: "2026-12-25T00:00:00+00:00",
      },
      {
        symbol: "ETH-USDT-SWAP",
        count: 281,
        firstTime: "2026-09-22T16:00:00+00:00",
        lastTime: "2026-12-25T00:00:00+00:00",
      },
    ]);
  });

  test("keeps a symbol whose funding rates were not recorded, without inventing a count", () => {
    const source = backtestSourceDataSchema.parse({ symbols: { "BTC-USDT-SWAP": {} } });

    expect(listFundingRows(source)).toEqual([
      { symbol: "BTC-USDT-SWAP", count: null, firstTime: null, lastTime: null },
    ]);
    expect(listFundingRows(EMPTY_SOURCE)).toEqual([]);
  });
});
