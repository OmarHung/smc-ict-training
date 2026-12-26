"use client";

import { useMemo } from "react";

import { FactList } from "@/components/FactList";
import { ResourceCard } from "@/components/ResourceCard";
import { COSTS_INCLUDED_NOTE } from "@/features/backtesting/backtests";
import { EquityChart } from "@/features/backtesting/EquityChart";
import {
  hasEnoughPoints,
  listEquityFacts,
  MIN_CHART_POINTS,
  summarizeEquity,
  toEquitySeriesData,
} from "@/features/backtesting/equityChartData";
import { EquityLegend } from "@/features/backtesting/EquityPanel";
import { usePaperEquity, type PaperPollInterval } from "@/hooks/usePaperTrading";
import { toResourceView } from "@/lib/resourceView";
import type { EquityPoint } from "@/types/backtest";

/** 圖表的高度：手機上矮一點，寬螢幕才有空間看出回撤的深淺。 */
const CHART_HEIGHT_CLASSES = "h-80 sm:h-100";

type EquityContentProps = {
  /** 帳戶的名稱，用來稱呼這張圖。 */
  name: string;
  points: readonly EquityPoint[];
};

/** 有資料時的內容：說明、文字摘要與圖表。資料點不夠畫出一條線時只說明原因，不畫圖。 */
function EquityContent({ name, points }: EquityContentProps) {
  // 內容沒變時交給圖表同一個物件，圖表才不會每次渲染都重畫。
  const data = useMemo(() => toEquitySeriesData(points), [points]);
  const summary = summarizeEquity(points);

  if (summary === null || !hasEnoughPoints(data)) {
    return (
      <p className="px-card pb-card text-muted" role="status">
        還沒有資料：後端回傳的資料點不到 {MIN_CHART_POINTS} 個，沒有足夠的資料點可以畫出權益曲線。
      </p>
    );
  }
  return (
    <div className="flex flex-col gap-4 px-card pb-card">
      <p className="text-small text-secondary" role="note">
        模擬交易的權益{COSTS_INCLUDED_NOTE}；曲線只畫到帳戶處理到的那一刻，不是即時的權益。
      </p>
      <FactList facts={listEquityFacts(summary)} />
      <div className={CHART_HEIGHT_CLASSES}>
        <EquityChart data={data} label={`${name} 的權益曲線與回撤`} />
      </div>
      <EquityLegend />
    </div>
  );
}

type PaperEquityPanelProps = {
  sessionId: string;
  name: string;
  pollInterval: PaperPollInterval;
};

/**
 * 一個帳戶的權益曲線與回撤（`GET /paper-trading/equity`），沿用回測的圖表。
 * 資料點不夠時不畫圖；畫出來的每一個值都來自後端，旁邊附上文字摘要。
 */
export function PaperEquityPanel({ sessionId, name, pollInterval }: PaperEquityPanelProps) {
  const query = usePaperEquity(sessionId, pollInterval);
  const view = toResourceView(query, "keep");

  return (
    <ResourceCard
      errorTitle="無法取得權益曲線"
      onRetry={() => void query.refetch()}
      title="權益曲線與回撤 Equity & Drawdown"
      view={view}
    >
      {(points) =>
        points === null ? (
          <p className="px-card pb-card text-muted" role="status">
            正在讀取權益曲線…
          </p>
        ) : (
          <EquityContent name={name} points={points} />
        )
      }
    </ResourceCard>
  );
}
