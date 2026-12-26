"use client";

import { DETAIL_GRID, DetailItem, DetailSection } from "@/components/DetailList";
import { ResourceCard } from "@/components/ResourceCard";
import { ActivitySection } from "@/features/backtesting/ActivitySection";
import { formatSignedMoney, formatSignedPercent } from "@/features/backtesting/backtestFormat";
import { CostNotice, WarningList } from "@/features/backtesting/HonestyNotices";
import { PerformanceFactItem } from "@/features/backtesting/PerformanceFactList";
import { listOverviewFacts } from "@/features/backtesting/performanceFacts";
import {
  BeforeCostsSection,
  DrawdownSection,
  HoldingSection,
  OtherUnavailable,
  RiskRatioSection,
} from "@/features/backtesting/PerformanceSections";
import {
  CostSection,
  DirectionSection,
  MonthlySection,
} from "@/features/backtesting/PerformanceTables";
import { usePaperPerformance, type PaperPollInterval } from "@/hooks/usePaperTrading";
import { toResourceView } from "@/lib/resourceView";
import type { BacktestMetrics } from "@/types/backtest";
import type { PaperPerformance } from "@/types/paperTrading";

import { describePaperOrderStatus } from "./paperLabels";
import { AsOfNote, NoDataYet, SMALL_SAMPLE_TRADES, SmallSampleNotice } from "./PaperNotices";
import { rewordLabels, toPaperMetrics, toPaperWording } from "./paperWording";

type ReportNoticesProps = {
  performance: PaperPerformance;
  /** 這份報告的統計（已經確定有內容，文字已經換成模擬交易的用語）。 */
  metrics: BacktestMetrics;
};

/**
 * 報告裡哪些數字含還持有的部位、哪些只算已經出場的交易。兩種數字放在同一份報告裡，
 * 不說清楚的話，會把含未實現損益的報酬率跟只算已出場交易的勝率當成同一批交易的結果。
 */
function ScopeNote() {
  return (
    <p className="text-small text-secondary" role="note">
      期末權益、淨損益、總報酬率、每月報酬與回撤包含還持有的部位的未實現損益（以{" "}
      <span className="figure">as_of</span>{" "}
      那一根的收盤價計算）；勝率、獲利因子、平均 R、成本拆分與「未扣成本」的對照數字只算已經出場的交易。
    </p>
  );
}

/**
 * 成本拆分與「未扣成本」的數字只算已經出場的交易，總報酬率卻已經扣掉還持有的部位付過的成本：
 * 兩邊的範圍不同，還持有部位時不能拿來相減。
 */
function OpenCostNote() {
  return (
    <p className="text-small text-secondary" role="note">
      還持有的部位已經付的手續費與資金費率已經從餘額扣除，但不在成本拆分裡；還持有部位時，「未扣成本」的數字不能直接和總報酬率、淨損益相減。
    </p>
  );
}

/**
 * 報告最上面、一律看得到的說明：數字是哪一刻的、哪些數字含未實現損益、扣了哪些成本、樣本夠不夠，
 * 以及後端對這個帳戶與這份報告的提醒（全部列出，不收合）。
 */
function ReportNotices({ performance, metrics }: ReportNoticesProps) {
  return (
    <div className="flex flex-col gap-3 px-card">
      <AsOfNote asOf={performance.as_of} />
      <ScopeNote />
      <OpenCostNote />
      <CostNotice costsIncluded={performance.costs_included} />
      <SmallSampleNotice isSmallSample={performance.is_small_sample} />
      <WarningList
        title="市場資料與模型的提醒"
        warnings={performance.warnings.map(toPaperWording)}
      />
      <WarningList title="績效報告的提醒" warnings={metrics.warnings ?? []} />
    </div>
  );
}

/** 總覽：總報酬率、淨損益，以及權益、交易筆數、勝率、獲利因子、期望值與各種 R。數字不用獲利或虧損的顏色。 */
function OverviewSection({ metrics }: { metrics: BacktestMetrics }) {
  return (
    <DetailSection className="px-card" title="總覽 Overview">
      <dl aria-label="總覽" className={DETAIL_GRID}>
        <DetailItem label="總報酬率">
          <span className="figure text-ink">{formatSignedPercent(metrics.total_return_pct)}</span>
        </DetailItem>
        <DetailItem label="淨損益">
          <span className="figure text-ink">{formatSignedMoney(metrics.net_profit)}</span>
        </DetailItem>
        {rewordLabels(listOverviewFacts(metrics)).map((fact) => (
          <PerformanceFactItem fact={fact} key={fact.label} />
        ))}
      </dl>
      <OtherUnavailable metrics={metrics} />
    </DetailSection>
  );
}

function ReportBody({ performance }: { performance: PaperPerformance }) {
  if (performance.metrics === null) {
    return (
      <NoDataYet>
        這個帳戶還沒處理過任何一根 K 線，沒有績效報告。交易累積到 {SMALL_SAMPLE_TRADES}{" "}
        筆以上，統計量才有參考價值。
      </NoDataYet>
    );
  }
  // 後端寫在報告裡的文字一律先換成模擬交易的用語，底下沿用自回測的每一個區塊都不會出現「回測」。
  const metrics = toPaperMetrics(performance.metrics);

  return (
    <div className="flex flex-col gap-6 pb-card">
      <ReportNotices metrics={metrics} performance={performance} />
      <OverviewSection metrics={metrics} />
      <DrawdownSection metrics={metrics} />
      <RiskRatioSection metrics={metrics} />
      <DirectionSection metrics={metrics} />
      <HoldingSection metrics={metrics} />
      <MonthlySection metrics={metrics} />
      <CostSection metrics={metrics} />
      <BeforeCostsSection metrics={metrics} />
      <ActivitySection
        describeOrder={describePaperOrderStatus}
        metrics={metrics}
        reword={toPaperWording}
      />
    </div>
  );
}

type PaperPerformanceReportProps = {
  sessionId: string;
  pollInterval: PaperPollInterval;
};

/**
 * 一個帳戶到 `as_of` 為止的績效報告（`GET /paper-trading/performance`），沿用回測報告的各個區塊。
 * 期末權益、淨損益、總報酬率、每月報酬與回撤包含還持有的部位的未實現損益；勝率、獲利因子、平均 R、成本拆分與
 * 「未扣成本」的對照數字只算已經出場的交易。
 * 所有績效都已扣除交易成本；交易不到 30 筆時明確說明統計量不能當作策略有效或無效的證據。
 * 還沒有報告時說還沒有資料，不顯示 0；這裡不從數字推論任何結論。
 */
export function PaperPerformanceReport({ sessionId, pollInterval }: PaperPerformanceReportProps) {
  const query = usePaperPerformance(sessionId, pollInterval);
  const view = toResourceView(query, "keep");

  return (
    <ResourceCard
      errorTitle="無法取得績效報告"
      onRetry={() => void query.refetch()}
      title="績效報告 Performance"
      view={view}
    >
      {(performance) =>
        performance === null ? (
          <p className="px-card pb-card text-muted" role="status">
            正在讀取績效報告…
          </p>
        ) : (
          <ReportBody performance={performance} />
        )
      }
    </ResourceCard>
  );
}
