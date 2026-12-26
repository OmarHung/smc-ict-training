import { describe, expect, test } from "vitest";

import { backtestMetricsSchema } from "@/types/backtest";

import { rewordErrors, rewordLabels, toPaperMetrics, toPaperWording } from "./paperWording";

/** 後端完全沒有附上任何內容的報告：每個欄位都是 null。 */
const EMPTY_METRICS = backtestMetricsSchema.parse({});

describe("toPaperWording", () => {
  test("says paper trading wherever the reused text says backtest", () => {
    expect(toPaperWording("回測必須包含滑價；回測開始時的帳戶權益")).toBe(
      "模擬交易必須包含滑價；模擬交易開始時的帳戶權益",
    );
  });

  test("leaves text that does not mention backtests untouched", () => {
    expect(toPaperWording("請至少選擇一個標的。")).toBe("請至少選擇一個標的。");
  });
});

describe("rewordLabels", () => {
  test("rewords the names and keeps the values", () => {
    const facts = [
      { label: "回測天數", value: "344 天" },
      { label: "交易筆數", value: "130" },
    ];

    expect(rewordLabels(facts)).toEqual([
      { label: "模擬交易天數", value: "344 天" },
      { label: "交易筆數", value: "130" },
    ]);
  });

  test("does not change the list it was given", () => {
    const facts = [{ label: "回測天數", value: "344 天" }];

    rewordLabels(facts);

    expect(facts).toEqual([{ label: "回測天數", value: "344 天" }]);
  });
});

describe("rewordErrors", () => {
  test("rewords every message and keeps the fields", () => {
    const errors = { name: "請輸入回測名稱。", symbols: "請至少選擇一個標的。" };

    expect(rewordErrors(errors)).toEqual({
      name: "請輸入模擬交易名稱。",
      symbols: "請至少選擇一個標的。",
    });
  });

  test("keeps a field without a message as it is", () => {
    const errors: Partial<Record<"name" | "symbols", string>> = { name: undefined };

    expect(rewordErrors(errors)).toEqual({ name: undefined });
  });
});

describe("toPaperMetrics", () => {
  test("rewords why a ratio could not be worked out and keeps its value", () => {
    const metrics = toPaperMetrics({
      ...EMPTY_METRICS,
      sharpe: { value: null, reason: "回測不到 30 天" },
      sortino: { value: 1.25, reason: null },
    });

    expect(metrics.sharpe).toEqual({ value: null, reason: "模擬交易不到 30 天" });
    expect(metrics.sortino).toEqual({ value: 1.25, reason: null });
    expect(metrics.calmar).toBeNull();
  });

  test("rewords every reason and warning the backend wrote", () => {
    const metrics = toPaperMetrics({
      ...EMPTY_METRICS,
      unavailable: { win_rate: "回測沒有任何交易", profit_factor: "沒有虧損的交易" },
      warnings: ["回測期間不到 30 天", "市場資料有缺口"],
    });

    expect(metrics.unavailable).toEqual({
      win_rate: "模擬交易沒有任何交易",
      profit_factor: "沒有虧損的交易",
    });
    expect(metrics.warnings).toEqual(["模擬交易期間不到 30 天", "市場資料有缺口"]);
  });

  test("leaves the figures and whatever the report does not have as they are", () => {
    const source = { ...EMPTY_METRICS, final_equity: 10_168.25, trades: 3 };

    const metrics = toPaperMetrics(source);

    expect(metrics).toEqual(source);
    expect(metrics.unavailable).toBeNull();
    expect(metrics.warnings).toBeNull();
  });

  test("does not change the report it was given", () => {
    const source = { ...EMPTY_METRICS, warnings: ["回測期間不到 30 天"] };

    toPaperMetrics(source);

    expect(source.warnings).toEqual(["回測期間不到 30 天"]);
  });
});
