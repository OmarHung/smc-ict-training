"use client";

import { useMemo } from "react";

import { Card } from "@/components/Card";
import { FactList } from "@/components/FactList";
import { ResourceCard } from "@/components/ResourceCard";
import { useBacktestEquity } from "@/hooks/useBacktests";
import { toResourceView } from "@/lib/resourceView";
import type { BacktestResult, EquityPoint } from "@/types/backtest";

import { COSTS_INCLUDED_NOTE } from "./backtests";
import { EquityChart } from "./EquityChart";
import {
  hasEnoughPoints,
  listEquityFacts,
  MIN_CHART_POINTS,
  summarizeEquity,
  toEquitySeriesData,
} from "./equityChartData";
import { CostNotice, InSampleMark } from "./HonestyNotices";

const TITLE = "權益曲線與回撤 Equity & Drawdown";

/** 圖表的高度：手機上矮一點，寬螢幕才有空間看出回撤的深淺。 */
const CHART_HEIGHT_CLASSES = "h-80 sm:h-100";

type ResultProps = {
  /** 要看的那個策略。 */
  result: BacktestResult;
};

/**
 * 曲線旁邊一定要有的說明：權益扣了哪些成本，以及這條曲線有沒有包含樣本內的交易。
 * 包含樣本內的交易時，往上走的曲線不代表模型有效，標記要跟著曲線一起出現。
 */
function EquityNotes({ result }: ResultProps) {
  return (
    <div className="flex flex-col items-start gap-2">
      {result.costs_included ? (
        <p className="text-small text-secondary" role="note">
          權益{COSTS_INCLUDED_NOTE}。
        </p>
      ) : (
        <CostNotice costsIncluded={false} />
      )}
      <InSampleMark result={result} />
    </div>
  );
}

/** 三條線各是什麼，以及曲線是怎麼壓縮的。 */
export function EquityLegend() {
  return (
    <div className="flex flex-col gap-1 text-small text-muted">
      <p>
        上方的實線是權益（含未實現損益），虛線是每一段期間裡最低的權益（
        <span className="figure">equity_low</span>）；下方是回撤（
        <span className="figure">drawdown_pct</span>
        ）：權益從先前高點跌掉的比例，畫成負的百分比。時間軸是 UTC。
      </p>
      <p>
        曲線最多壓縮成約 2,000
        個點，每個點代表一段時間，保留那一段最後的權益、最低的權益與最深的回撤。
      </p>
    </div>
  );
}

type EquityContentProps = ResultProps & {
  /** 後端回傳的權益曲線。 */
  points: readonly EquityPoint[];
};

/** 有資料時的內容：說明、文字摘要與圖表。資料點不夠畫出一條線時只說明原因，不畫圖。 */
function EquityContent({ result, points }: EquityContentProps) {
  // 內容沒變時交給圖表同一個物件，圖表才不會每次渲染都重畫。
  const data = useMemo(() => toEquitySeriesData(points), [points]);
  const summary = summarizeEquity(points);

  if (summary === null || !hasEnoughPoints(data)) {
    return (
      <p className="px-card pb-card text-muted">
        後端回傳的資料點不到 {MIN_CHART_POINTS} 個，沒有足夠的資料點可以畫出權益曲線。
      </p>
    );
  }

  return (
    <div className="flex flex-col gap-4 px-card pb-card">
      <EquityNotes result={result} />
      <FactList facts={listEquityFacts(summary)} />
      <div className={CHART_HEIGHT_CLASSES}>
        <EquityChart data={data} label={`${result.label} 的權益曲線與回撤`} />
      </div>
      <EquityLegend />
    </div>
  );
}

type EquityPanelProps = ResultProps & {
  jobId: string;
};

/** 有交易的策略：向後端取得這個策略的權益曲線。 */
function EquityCurve({ jobId, result }: EquityPanelProps) {
  const query = useBacktestEquity(jobId, result.variant);
  const view = toResourceView(query, "keep");

  return (
    <ResourceCard
      errorTitle="無法取得權益曲線"
      onRetry={() => void query.refetch()}
      title={TITLE}
      view={view}
    >
      {(points) =>
        points === null ? (
          <p className="px-card pb-card text-muted" role="status">
            正在讀取權益曲線…
          </p>
        ) : (
          <EquityContent points={points} result={result} />
        )
      }
    </ResourceCard>
  );
}

/** 沒有任何交易的策略：權益一直停在起始資金，畫出來會像一張正常的圖，所以不畫也不查詢。 */
function NoTradesState() {
  return (
    <Card title={TITLE}>
      <p className="px-card pb-card text-muted">
        這個策略沒有任何交易，沒有權益曲線可以畫：權益一直停在起始資金，畫出來只會是一條看似正常的水平線。
      </p>
    </Card>
  );
}

/**
 * 一個策略的權益曲線與回撤（`GET /backtests/{id}/equity`）。
 * 沒有任何交易、或資料點不夠時不畫圖；畫出來的每一個值都來自後端，旁邊附上文字摘要。
 */
export function EquityPanel({ jobId, result }: EquityPanelProps) {
  if (result.trade_count === 0) {
    return <NoTradesState />;
  }
  return <EquityCurve jobId={jobId} result={result} />;
}
