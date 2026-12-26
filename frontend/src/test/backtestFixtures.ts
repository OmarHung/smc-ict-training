import { z } from "zod";

import {
  backtestDetailSchema,
  backtestJobSchema,
  backtestOptionsSchema,
  backtestTradeDetailSchema,
  backtestTradeSchema,
  equityPointSchema,
  groupMetricSchema,
  type BacktestDetail,
  type BacktestJob,
  type BacktestResult,
  type TradesMeta,
} from "@/types/backtest";

import detailInSample from "./backtestSamples/detailInSample.json";
import detailOutOfSample from "./backtestSamples/detailOutOfSample.json";
import detailRule from "./backtestSamples/detailRule.json";
import equity from "./backtestSamples/equity.json";
import groupMetrics from "./backtestSamples/groupMetrics.json";
import list from "./backtestSamples/list.json";
import options from "./backtestSamples/options.json";
import tradeDetail from "./backtestSamples/tradeDetail.json";
import tradesAiVariant from "./backtestSamples/tradesAiVariant.json";
import tradesPage from "./backtestSamples/tradesPage.json";
import type { StubResponse } from "./stubBackend";

/**
 * 回測功能的測試專用資料：`backtestSamples/` 裡是後端 `/api/v1/backtests/*` 用真實資料跑出來的回應
 * （envelope 的 `data`），數字沒有改過，只裁短了三個地方：
 * - 儲存的設定（`spec`）：每個 Setup 定義只留名稱、時間框架與說明，`smc_configs` 清空；
 * - 樣本外的那一個回測（`detailOutOfSample`）只留基準與 expected-r-lgbm 兩個策略；
 * - 交易與權益曲線是後端回應的前幾筆。
 * 這些回應是回測引擎 1.0.0 的。後端之後在每個策略的摘要加了 `is_small_sample`，
 * 樣本裡是照後端的算法補上的（交易不到 30 筆是 true）；1.1.0 新增的其他欄位由各個測試自己蓋上去。
 * 只能被 *.test.ts(x) 匯入；畫面上的資料一律來自後端 API。
 *
 * `RAW_*` 是後端回應的原樣（給 `stubBackend` 用，讓元件走真正的解析）；
 * 其他的常數是通過 schema 之後的樣子（直接傳給元件與純函式）。
 */

export const BACKTEST_PATHS = {
  options: "/api/v1/backtests/options",
  backtests: "/api/v1/backtests",
} as const;

export function backtestPath(jobId: string): string {
  return `${BACKTEST_PATHS.backtests}/${jobId}`;
}

export function backtestRetryPath(jobId: string): string {
  return `${backtestPath(jobId)}/retry`;
}

/** 交易查詢的路徑；`query` 是不含問號的查詢字串，預設是基準策略的第一頁。 */
export function tradesPath(jobId: string, query = "variant=rule&limit=25&offset=0"): string {
  return `${backtestPath(jobId)}/trades?${query}`;
}

export function tradePath(jobId: string, sequence: number, variant = "rule"): string {
  return `${backtestPath(jobId)}/trades/${sequence}?variant=${encodeURIComponent(variant)}`;
}

export function equityPath(jobId: string, variant = "rule"): string {
  return `${backtestPath(jobId)}/equity?variant=${encodeURIComponent(variant)}`;
}

export function groupMetricsPath(jobId: string, variant = "rule"): string {
  return `${backtestPath(jobId)}/metrics?variant=${encodeURIComponent(variant)}`;
}

export const RAW_OPTIONS = options;
export const RAW_JOBS = list;
export const RAW_RULE_DETAIL = detailRule;
export const RAW_IN_SAMPLE_DETAIL = detailInSample;
export const RAW_OUT_OF_SAMPLE_DETAIL = detailOutOfSample;
export const RAW_TRADES_PAGE = tradesPage;
export const RAW_AI_TRADES_PAGE = tradesAiVariant;
export const RAW_TRADE_DETAIL = tradeDetail;
export const RAW_EQUITY = equity;
export const RAW_GROUP_METRICS = groupMetrics;

export const BACKTEST_OPTIONS = backtestOptionsSchema.parse(options);

/** 清單：樣本外的 AI 比較、包含樣本內的 AI 比較、只有純規則的回測（新的在前）。 */
export const BACKTEST_JOBS: BacktestJob[] = z.array(backtestJobSchema).parse(list);

function jobAt(index: number): BacktestJob {
  const job = BACKTEST_JOBS[index];
  if (job === undefined) {
    throw new Error(`清單的樣本沒有第 ${index + 1} 個回測`);
  }
  return job;
}

export const OUT_OF_SAMPLE_JOB = jobAt(0);
export const IN_SAMPLE_JOB = jobAt(1);
export const RULE_JOB = jobAt(2);

/** 只有純規則策略：130 筆、報酬率 −15.91%，四月觸發最大回撤限制之後沒有再開新倉。 */
export const RULE_DETAIL: BacktestDetail = backtestDetailSchema.parse(detailRule);

/**
 * 回測範圍包含模型看過答案的期間。expected-r-lgbm 的 +230% 是樣本內的結果（183 筆裡 135 筆），
 * 不能當成績效；另外兩個 AI 策略分別只有 3 筆與 0 筆交易。
 */
export const IN_SAMPLE_DETAIL: BacktestDetail = backtestDetailSchema.parse(detailInSample);

/** 回測範圍整段在樣本外：結論是「看不出差別」。 */
export const OUT_OF_SAMPLE_DETAIL: BacktestDetail = backtestDetailSchema.parse(detailOutOfSample);

export const RULE_VARIANT = "rule";
export const LGBM_VARIANT = "ai:90bf1bc3-2143-46e9-bb62-593908f5b35a";
export const LR_VARIANT = "ai:097b1694-ccbf-48ad-8716-bc734b962db5";
export const EXPECTED_R_VARIANT = "ai:e081ceec-4a53-403b-b0e6-24e91e3f7302";

export const LGBM_MODEL_ID = "90bf1bc3-2143-46e9-bb62-593908f5b35a";
export const EXPECTED_R_MODEL_ID = "e081ceec-4a53-403b-b0e6-24e91e3f7302";

/** 某個回測裡指定代號的策略；樣本裡沒有就讓測試失敗，而不是悄悄拿到 undefined。 */
export function resultOf(detail: BacktestDetail, variant: string): BacktestResult {
  const result = detail.results.find((candidate) => candidate.variant === variant);
  if (result === undefined) {
    throw new Error(`回測 ${detail.name} 的樣本沒有策略 ${variant}`);
  }
  return result;
}

/** 純規則策略（基準）。 */
export const RULE_RESULT = resultOf(RULE_DETAIL, RULE_VARIANT);
/** 包含樣本內的 +230%：`in_sample_trades` 135、結論是資料不足。 */
export const IN_SAMPLE_RESULT = resultOf(IN_SAMPLE_DETAIL, EXPECTED_R_VARIANT);
/** 只有 3 筆交易，全部在樣本內。 */
export const FEW_TRADES_RESULT = resultOf(IN_SAMPLE_DETAIL, LGBM_VARIANT);
/** 沒有任何交易：勝率、獲利因子、平均 R、Sharpe 都是 null。 */
export const NO_TRADES_RESULT = resultOf(IN_SAMPLE_DETAIL, LR_VARIANT);
/** 整段在樣本外的 AI 策略：結論是看不出差別。 */
export const OUT_OF_SAMPLE_RESULT = resultOf(OUT_OF_SAMPLE_DETAIL, EXPECTED_R_VARIANT);

export const TRADES = z.array(backtestTradeSchema).parse(tradesPage.data);
export const TRADES_META: TradesMeta = tradesPage.meta;
/** AI 策略的交易帶有模型的分數。 */
export const AI_TRADES = z.array(backtestTradeSchema).parse(tradesAiVariant.data);
export const TRADE_DETAIL = backtestTradeDetailSchema.parse(tradeDetail);
export const EQUITY_POINTS = z.array(equityPointSchema).parse(equity);
export const GROUP_METRICS = z.array(groupMetricSchema).parse(groupMetrics);

/** 交易清單的回應帶有分頁的 `meta`。 */
export function tradesResponse(page: { data: unknown; meta: unknown }): StubResponse {
  return { status: 200, body: { success: true, data: page.data, error: null, meta: page.meta } };
}

const JOB_TIMESTAMPS = {
  created_at: "2026-12-26T05:10:00.000000Z",
  started_at: null,
  finished_at: null,
} as const;

/** 剛建立、還沒有開始執行的回測：沒有任何結果。 */
export const PENDING_JOB: BacktestJob = {
  ...RULE_JOB,
  ...JOB_TIMESTAMPS,
  id: "0f7d6f0e-2f0b-4d0e-9a55-0c1f6f1b7a01",
  name: "rule-2026-pending",
  status: "pending",
  stage: null,
  results: [],
  attempts: 0,
};

/** 執行到撮合階段的回測。 */
export const RUNNING_JOB: BacktestJob = {
  ...PENDING_JOB,
  id: "0f7d6f0e-2f0b-4d0e-9a55-0c1f6f1b7a02",
  name: "rule-2026-running",
  status: "running",
  stage: "simulating",
  started_at: "2026-12-26T05:10:02.000000Z",
  attempts: 1,
};

/** 在偵測 Setup 的階段失敗的回測。 */
export const FAILED_JOB: BacktestJob = {
  ...RUNNING_JOB,
  id: "0f7d6f0e-2f0b-4d0e-9a55-0c1f6f1b7a03",
  name: "rule-2026-failed",
  status: "failed",
  stage: "detecting",
  error_message: "BTC-USDT-SWAP 的 5m K 線在回測範圍內沒有資料",
  finished_at: "2026-12-26T05:10:09.000000Z",
};

/** 失敗的回測重新執行之後：回到等待中。 */
export const RETRIED_JOB: BacktestJob = {
  ...FAILED_JOB,
  status: "pending",
  stage: null,
  error_message: null,
  finished_at: null,
};

/** 還沒有結果的回測的明細：設定已經存好，但沒有資料來源與策略。 */
export const PENDING_DETAIL: BacktestDetail = {
  ...RULE_DETAIL,
  ...PENDING_JOB,
  results: [],
  source_data: null,
  source_data_version: null,
  warnings: [],
};

export const FAILED_DETAIL: BacktestDetail = { ...PENDING_DETAIL, ...FAILED_JOB, results: [] };

function failure(status: number, code: string, message: string): StubResponse {
  return {
    status,
    body: { success: false, data: null, error: { code, message, details: null }, meta: null },
  };
}

/** 手續費填 0 時後端的回應（實際的回應內容）。 */
export const ZERO_FEE_RESPONSE = failure(
  422,
  "VALIDATION_ERROR",
  "execution.taker_fee_pct 必須大於 0：回測必須包含手續費",
);

export const MODEL_NOT_USABLE_RESPONSE = failure(
  422,
  "MODEL_NOT_USABLE",
  "模型 expected-r-lgbm v4 不能用在這個回測：Setup 定義 silver_bullet_5m 不在它訓練用的資料集裡",
);

/** AI 過濾指定的模型不存在時後端的回應。 */
export const MODEL_NOT_FOUND_RESPONSE = failure(
  422,
  "MODEL_NOT_FOUND",
  "找不到模型 e081ceec-4a53-403b-b0e6-24e91e3f7302",
);

export const SYMBOL_NOT_FOUND_RESPONSE = failure(
  422,
  "SYMBOL_NOT_FOUND",
  "找不到標的 BTC-USDT-SWAP（交易所 okx）",
);

/** 等待中與執行中的回測已經達到上限（預設 20 個）：建立與重新執行都可能被拒絕。 */
export const TOO_MANY_ACTIVE_RESPONSE = failure(
  429,
  "TOO_MANY_ACTIVE_BACKTESTS",
  "等待中與執行中的回測已經有 20 個（上限 20 個）：請等它們完成再建立新的回測",
);

export const ALREADY_SUCCEEDED_RESPONSE = failure(
  409,
  "BACKTEST_ALREADY_SUCCEEDED",
  "回測 4a29195b-10bb-4fb4-a106-939f2b25c50f 已經完成，結果已經存下來；要換設定或資料，請建立新的回測",
);

export const NOT_READY_RESPONSE = failure(
  409,
  "BACKTEST_NOT_READY",
  "回測 0f7d6f0e-2f0b-4d0e-9a55-0c1f6f1b7a02 的狀態是 running，還沒有結果",
);

/** 查詢不存在的策略時後端的回應（實際的回應內容）。 */
export const UNKNOWN_VARIANT_RESPONSE = failure(
  404,
  "NOT_FOUND",
  "回測 4a29195b-10bb-4fb4-a106-939f2b25c50f 沒有名為 nope 的策略",
);

export const BACKTEST_NOT_FOUND_RESPONSE = failure(404, "NOT_FOUND", "找不到這個回測");
