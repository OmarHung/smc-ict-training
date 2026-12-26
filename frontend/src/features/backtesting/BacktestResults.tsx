"use client";

import { useState } from "react";

import type { BacktestDetail } from "@/types/backtest";

import { pickResult } from "./backtestDetailState";
import { BacktestProgress } from "./BacktestProgress";
import { EquityPanel } from "./EquityPanel";
import { GroupMetricsPanel } from "./GroupMetricsPanel";
import { PerformanceReport } from "./PerformanceReport";
import { StrategyComparison } from "./StrategyComparison";
import { TradesPanel } from "./TradesPanel";
import { VariantSwitcher } from "./VariantSwitcher";

type BacktestResultsProps = {
  job: BacktestDetail;
  /** 分組績效可以切換的維度（`GET /backtests/options`）；還不知道時為 null。 */
  dimensions: readonly string[] | null;
  /** 回測還在等待或執行，而且輪詢正常運作。 */
  isPolling: boolean;
};

/**
 * 回測的結果。還沒有結果時只說明目前的狀態；有結果時先是所有策略的比較，
 * 接著選一個策略，下面是它的績效報告、權益曲線、交易明細與分組績效。
 */
export function BacktestResults({ job, dimensions, isPolling }: BacktestResultsProps) {
  // 正在看哪一個策略只是這一頁的畫面狀態；還沒有選的時候看基準。
  const [selectedVariant, setSelectedVariant] = useState<string | null>(null);
  const result = pickResult(job.results, selectedVariant);

  if (result === null) {
    return <BacktestProgress isPolling={isPolling} job={job} />;
  }

  return (
    <>
      <StrategyComparison results={job.results} />
      <VariantSwitcher
        onChange={setSelectedVariant}
        results={job.results}
        selected={result.variant}
      />
      {/* 換策略時整個重來：交易的篩選、頁數與分組的維度都不帶到另一個策略。 */}
      <PerformanceReport key={`report:${result.variant}`} result={result} />
      <EquityPanel jobId={job.id} key={`equity:${result.variant}`} result={result} />
      <TradesPanel job={job} key={`trades:${result.variant}`} result={result} />
      <GroupMetricsPanel
        dimensions={dimensions}
        jobId={job.id}
        key={`groups:${result.variant}`}
        result={result}
      />
    </>
  );
}
