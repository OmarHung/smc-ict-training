"use client";

import Link from "next/link";
import { useMemo, useState } from "react";

import { Card } from "@/components/Card";
import { ErrorState } from "@/components/ErrorState";
import { PageHeader } from "@/components/PageHeader";
import { RefreshButton } from "@/components/RefreshButton";
import { Skeleton } from "@/components/Skeleton";
import { StaleNotice } from "@/components/StaleNotice";
import { useMarketSymbols } from "@/hooks/useMarketData";
import { resolveSymbol, symbolKey } from "@/lib/marketSymbols";
import { toResourceView } from "@/lib/resourceView";
import type { MarketSymbol, Timeframe } from "@/types/market";

import type { CandleBar } from "./candleBars";
import { CandleChartSection } from "./CandleChartSection";
import { describeChart, DEFAULT_CHART_TIMEFRAME } from "./chartSummary";
import { ChartToolbar } from "./ChartToolbar";
import { PatternEvidenceCard } from "./overlay/PatternEvidenceCard";
import { useAnalysisOverlay, type AnalysisOverlay } from "./overlay/useAnalysisOverlay";
import { useCandleHistory, type CandleHistory, type CandleSelection } from "./useCandleHistory";

/** 使用者在工具列上的選擇。 */
interface ChartChoice {
  /** 還沒選過標的時為 null，使用清單的第一個。 */
  symbolKey: string | null;
  timeframe: Timeframe;
  includeUnclosed: boolean;
}

/** K 線還沒載入時交給分析疊加的內容：沒有 K 線就不會查詢任何分析結果。 */
const NO_BARS: readonly CandleBar[] = [];

const INITIAL_CHOICE: ChartChoice = {
  symbolKey: null,
  timeframe: DEFAULT_CHART_TIMEFRAME,
  includeUnclosed: false,
};

function ToolbarSkeleton() {
  return (
    <div aria-hidden="true" className="flex flex-wrap gap-x-8 gap-y-4 px-card pb-4">
      <Skeleton className="h-control w-44" />
      <Skeleton className="h-control w-72 max-w-full" />
    </div>
  );
}

function NoSymbols() {
  return (
    <p className="px-card pb-card text-muted">
      後端沒有任何標的，還不能畫圖。先到
      <Link
        className="mx-1 text-ink underline decoration-control underline-offset-4 hover:decoration-ink"
        href="/market"
      >
        資料收集
      </Link>
      確認標的與同步工作。
    </p>
  );
}

type ChartBodyProps = {
  symbols: readonly MarketSymbol[];
  symbol: MarketSymbol;
  choice: ChartChoice;
  history: CandleHistory;
  overlay: AnalysisOverlay;
  onChange: (patch: Partial<ChartChoice>) => void;
};

/**
 * 工具列加上圖表。換了標的、時間框架或未收盤的開關時，用 key 重新建立圖表區塊，
 * 上一張圖的游標狀態不會留到下一張。
 */
function ChartBody({ symbols, symbol, choice, history, overlay, onChange }: ChartBodyProps) {
  return (
    <>
      <ChartToolbar
        includeUnclosed={choice.includeUnclosed}
        onIncludeUnclosedChange={(includeUnclosed) => onChange({ includeUnclosed })}
        onSymbolChange={(key) => onChange({ symbolKey: key })}
        onTimeframeChange={(timeframe) => onChange({ timeframe })}
        selectedSymbolKey={symbolKey(symbol)}
        symbols={symbols}
        timeframe={choice.timeframe}
      />
      <CandleChartSection
        history={history}
        includeUnclosed={choice.includeUnclosed}
        key={`${symbolKey(symbol)}:${choice.timeframe}:${choice.includeUnclosed}`}
        overlay={overlay}
        symbol={symbol}
        timeframe={choice.timeframe}
      />
    </>
  );
}

/** 卡片標題列右側：圖上所有時間的時區。 */
function UtcAxisNote() {
  return (
    <p className="text-small whitespace-nowrap text-muted">
      時間軸 <span className="figure text-ink">UTC</span>
    </p>
  );
}

function useSelection(symbol: MarketSymbol | null, choice: ChartChoice): CandleSelection | null {
  const exchange = symbol?.exchange;
  const code = symbol?.symbol;
  const { timeframe, includeUnclosed } = choice;

  return useMemo(() => {
    if (exchange === undefined || code === undefined) {
      return null;
    }
    return { exchange, symbol: code, timeframe, includeUnclosed };
  }, [exchange, code, timeframe, includeUnclosed]);
}

/**
 * 選定那一組 K 線，以及疊加在上面的分析結果。
 * 分析只查詢已經載入的 K 線範圍；K 線還沒載入時不會查詢任何分析結果。
 */
function useChartData(selection: CandleSelection | null) {
  const history = useCandleHistory(selection);
  const bars = history.view.kind === "ready" ? history.view.data : NO_BARS;
  const overlay = useAnalysisOverlay(selection, bars);
  const reloadAll = () => {
    history.reload();
    overlay.reload();
  };

  return { history, overlay, reloadAll };
}

/**
 * K 線圖頁的資料來源與版面：標的清單、使用者的選擇、選定那一組 K 線的載入，
 * 以及疊加在上面的分析結果（這組 K 線最新完成的分析，範圍只限已經載入的 K 線）。
 * 圖表上的每一根 K 線與每一個標記都來自後端 API；取不到、還在載入或沒有資料時各有自己的畫面。
 */
export function MarketChart() {
  const symbolsQuery = useMarketSymbols();
  const symbolsView = toResourceView(symbolsQuery, "keep");
  const [choice, setChoice] = useState<ChartChoice>(INITIAL_CHOICE);

  const symbols = symbolsView.kind === "ready" ? symbolsView.data : null;
  const symbol = symbols === null ? null : resolveSymbol(symbols, choice.symbolKey);
  const { history, overlay, reloadAll } = useChartData(useSelection(symbol, choice));
  const update = (patch: Partial<ChartChoice>) => setChoice((current) => ({ ...current, ...patch }));
  const isLoading =
    symbolsView.kind === "loading" || (symbol !== null && history.view.kind === "loading");

  return (
    <div className="flex flex-col gap-gutter">
      <PageHeader
        actions={<RefreshButton disabled={symbol === null} onClick={reloadAll} />}
        summary={symbol === null ? "選擇標的與時間框架來檢視 K 線。" : describeChart(history.view)}
        title="K 線圖 Chart"
      />
      <Card aside={<UtcAxisNote />} isBusy={isLoading} title="K 線與成交量 Candles">
        {symbolsView.kind === "error" && (
          <ErrorState
            error={symbolsView.error}
            lastSuccessAt={symbolsView.lastSuccessAt}
            onRetry={() => void symbolsQuery.refetch()}
            title="無法取得標的清單"
          />
        )}
        {symbolsView.kind === "loading" && <ToolbarSkeleton />}
        {symbols !== null && symbol === null && <NoSymbols />}
        {symbols !== null && symbol !== null && (
          <ChartBody
            choice={choice}
            history={history}
            onChange={update}
            overlay={overlay}
            symbol={symbol}
            symbols={symbols}
          />
        )}
        {symbolsView.kind === "ready" && symbolsView.refreshError !== null && (
          <StaleNotice code={symbolsView.refreshError.code} />
        )}
      </Card>
      {symbol !== null && (
        <PatternEvidenceCard symbol={symbol.symbol} timeframe={choice.timeframe} />
      )}
    </div>
  );
}
