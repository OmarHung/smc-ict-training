import { DETAIL_GRID, DetailItem, DetailSection } from "@/components/DetailList";
import { StatusBadge } from "@/components/StatusBadge";
import type { BacktestMetrics, BacktestResult } from "@/types/backtest";

import { BEFORE_COSTS_LABEL } from "./backtests";
import { NetProfitFigure, ReturnFigure } from "./HonestyNotices";
import {
  listBeforeCostFacts,
  listDrawdownFacts,
  listHoldingFacts,
  listOtherUnavailable,
  listOverviewFacts,
  listRatioFacts,
} from "./performanceFacts";
import { PerformanceFactItem, PerformanceFactList } from "./PerformanceFactList";

/** 後端判定「樣本太少」的門檻（backend/app/modules/backtesting/metrics.py 的 MIN_TRADES_FOR_STATISTICS）。 */
const SMALL_SAMPLE_TRADES = 30;

type MetricsProps = {
  metrics: BacktestMetrics;
};

/** 交易太少時的標記：統計量還是照實顯示，但要說清楚它們不可靠。 */
function SmallSampleNote({ metrics }: MetricsProps) {
  if (metrics.is_small_sample !== true) {
    return null;
  }
  return (
    <p className="flex flex-wrap items-center gap-x-3 gap-y-1 text-small text-warning">
      <StatusBadge label="樣本太少" tone="warning" />
      交易不到 {SMALL_SAMPLE_TRADES} 筆，統計量的不確定性很大。
    </p>
  );
}

/** 後端說算不出來、但上面的清單沒有對應項目的指標：代碼與原因原樣列出。 */
function OtherUnavailable({ metrics }: MetricsProps) {
  const others = listOtherUnavailable(metrics);
  if (others.length === 0) {
    return null;
  }
  return (
    <div className="flex flex-col gap-1 text-small text-muted">
      <p>無法計算的指標</p>
      <ul aria-label="無法計算的指標" className="flex flex-col gap-1">
        {others.map(({ metric, reason }) => (
          <li className="break-words" key={metric}>
            <span className="figure text-secondary">{metric}</span>：{reason}
          </li>
        ))}
      </ul>
    </div>
  );
}

/**
 * 總覽：總報酬率與淨損益（顏色由 `ReturnFigure` 決定，包含樣本內的績效不會用獲利的顏色），
 * 以及權益、交易筆數、勝率、獲利因子、期望值與各種 R。
 */
export function OverviewSection({ result }: { result: BacktestResult }) {
  const { metrics } = result;

  return (
    <DetailSection className="px-card" title="總覽 Overview">
      <SmallSampleNote metrics={metrics} />
      <dl aria-label="總覽" className={DETAIL_GRID}>
        <DetailItem label="總報酬率">
          <ReturnFigure result={result} />
        </DetailItem>
        <DetailItem label="淨損益">
          <NetProfitFigure result={result} />
        </DetailItem>
        {listOverviewFacts(metrics).map((fact) => (
          <PerformanceFactItem fact={fact} key={fact.label} />
        ))}
      </dl>
      <OtherUnavailable metrics={metrics} />
    </DetailSection>
  );
}

/** 最大回撤：權益（含未實現損益）從先前高點跌掉的最大比例與金額，以及回復了沒有。 */
export function DrawdownSection({ metrics }: MetricsProps) {
  return (
    <DetailSection className="px-card" title="最大回撤 Max Drawdown">
      <PerformanceFactList facts={listDrawdownFacts(metrics)} label="最大回撤" />
    </DetailSection>
  );
}

/** Sharpe / Sortino / Calmar。算不出來的顯示破折號與原因。 */
export function RiskRatioSection({ metrics }: MetricsProps) {
  return (
    <DetailSection className="px-card" title="風險調整後的報酬 Risk-adjusted">
      <p className="text-small text-muted">
        用每日（UTC）權益報酬計算，一年以 365 天年化，無風險利率當作 0。算不出來的比值顯示破折號與原因。
      </p>
      <PerformanceFactList facts={listRatioFacts(metrics)} label="風險調整後的報酬" />
    </DetailSection>
  );
}

/** 持有時間（進場成交到最後一次出場），以及最長的連勝與連敗。 */
export function HoldingSection({ metrics }: MetricsProps) {
  return (
    <DetailSection className="px-card" title="持有時間與連續勝敗 Holding & Streaks">
      <PerformanceFactList facts={listHoldingFacts(metrics)} label="持有時間與連續勝敗" />
    </DetailSection>
  );
}

/**
 * 沒有扣成本的數字。自己一個區塊、用較淡的顏色，每一項都標明「未扣成本」：
 * 它們只用來看成本吃掉了多少，不是績效。
 */
export function BeforeCostsSection({ metrics }: MetricsProps) {
  return (
    <DetailSection
      className="mx-card rounded-chip border border-rule px-3 py-3"
      title={`${BEFORE_COSTS_LABEL}（對照用）Before Costs`}
    >
      <p className="text-small text-muted">
        下面是只看價格、{BEFORE_COSTS_LABEL}的數字，只用來對照成本吃掉了多少，不是這個策略的績效。
      </p>
      <PerformanceFactList
        facts={listBeforeCostFacts(metrics)}
        isMuted
        label={`${BEFORE_COSTS_LABEL}的數字`}
      />
    </DetailSection>
  );
}
