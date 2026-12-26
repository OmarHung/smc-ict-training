import { Card } from "@/components/Card";
import { formatCount } from "@/lib/format";
import type { BacktestResult } from "@/types/backtest";

import { ActivitySection } from "./ActivitySection";
import { hasInSampleTrades, hasUnknownSamplePeriod } from "./backtests";
import { CostNotice, InSampleMark, NoTradesMark, WarningList } from "./HonestyNotices";
import {
  BeforeCostsSection,
  DrawdownSection,
  HoldingSection,
  OverviewSection,
  RiskRatioSection,
} from "./PerformanceSections";
import { CostSection, DirectionSection, MonthlySection } from "./PerformanceTables";

const TITLE = "績效報告 Performance";

type PerformanceReportProps = {
  /** 要看的那個策略。 */
  result: BacktestResult;
};

/** 樣本內的交易對整體績效的影響，寫成一句話。 */
function describeInSampleImpact(inSampleTrades: number): string {
  const count = formatCount(inSampleTrades);
  return `這個策略有 ${count} 筆交易在模型看過答案的期間，整體績效高估了模型的效果，不能當作績效的預期；請只看樣本外的比較。`;
}

const UNKNOWN_SAMPLE_PERIOD_IMPACT =
  "後端不知道這個模型的訓練資料涵蓋到什麼時候，分不出樣本外的期間：這個策略的績效可能包含模型看過答案的期間，不能當作模型有效的證據。";

/** 這個策略的績效為什麼不能當作模型的成果；可以當作成果看待時是 null。 */
function describeOverstatement(result: BacktestResult): string | null {
  if (hasUnknownSamplePeriod(result)) {
    return UNKNOWN_SAMPLE_PERIOD_IMPACT;
  }
  // 基準沒有樣本內的概念（null）；AI 策略要真的有樣本內的交易才標示。
  if (result.in_sample_trades === null || !hasInSampleTrades(result)) {
    return null;
  }
  return describeInSampleImpact(result.in_sample_trades);
}

/**
 * 這個策略有交易在模型看過答案的期間（或不知道有沒有）：整體績效高估，
 * 標記與說明緊跟在成本的說明後面。
 */
function InSampleNotice({ result }: PerformanceReportProps) {
  const impact = describeOverstatement(result);
  if (impact === null) {
    return null;
  }
  return (
    <div className="flex flex-col items-start gap-1.5">
      <InSampleMark result={result} />
      <p className="text-small text-warning">{impact}</p>
    </div>
  );
}

/** 沒有任何交易的策略：下面的指標都沒有意義，先說清楚。 */
function NoTradesNotice({ result }: PerformanceReportProps) {
  if (result.trade_count !== 0) {
    return null;
  }
  return (
    <div className="flex flex-col items-start gap-1.5">
      <NoTradesMark result={result} />
      <p className="text-small text-secondary">沒有任何交易：下面的績效指標都沒有意義。</p>
    </div>
  );
}

/**
 * 報告最上面、一律看得到的說明：是哪一個策略、扣了哪些成本、有沒有包含樣本內的交易、
 * 有沒有交易，以及後端對這個策略的提醒（原樣列出，不收合）。
 */
function ReportNotices({ result }: PerformanceReportProps) {
  return (
    <div className="flex flex-col gap-3 px-card">
      <p className="break-words text-ink">
        <span className="text-muted">策略：</span>
        {result.label}
      </p>
      <CostNotice costsIncluded={result.costs_included} />
      <InSampleNotice result={result} />
      <NoTradesNotice result={result} />
      <WarningList title="這個策略的提醒" warnings={result.metrics.warnings ?? []} />
    </div>
  );
}

/**
 * 一個策略完整的績效報告：總覽、最大回撤、風險調整後的報酬、多 / 空表現、持有時間、每月報酬、
 * 交易成本、未扣成本的對照，以及訊號、決策與進場單。
 *
 * 內容完全來自後端的 `metrics`：所有績效都已扣除交易成本，沒有扣的另外放在標明「未扣成本」的區塊；
 * 報告裡沒有的值顯示破折號（算不出來的附上原因），這裡不從數字推論任何結論。
 */
export function PerformanceReport({ result }: PerformanceReportProps) {
  const { metrics } = result;

  return (
    <Card title={TITLE}>
      <div className="flex flex-col gap-6 pb-card">
        <ReportNotices result={result} />
        <OverviewSection result={result} />
        <DrawdownSection metrics={metrics} />
        <RiskRatioSection metrics={metrics} />
        <DirectionSection metrics={metrics} />
        <HoldingSection metrics={metrics} />
        <MonthlySection metrics={metrics} />
        <CostSection metrics={metrics} />
        <BeforeCostsSection metrics={metrics} />
        <ActivitySection metrics={metrics} />
      </div>
    </Card>
  );
}
