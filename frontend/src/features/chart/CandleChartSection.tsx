"use client";

import Link from "next/link";
import { useMemo, useState } from "react";

import { Button } from "@/components/Button";
import { ErrorState } from "@/components/ErrorState";
import { Skeleton } from "@/components/Skeleton";
import type { MarketSymbol, Timeframe } from "@/types/market";

import type { CandleBar } from "./candleBars";
import { CandleLegend } from "./CandleLegend";
import { CandlestickChart } from "./CandlestickChart";
import { resolvePricePrecision } from "./chartFormat";
import { formatBarTime } from "./chartSummary";
import { AnalysisOverlayLayer } from "./overlay/AnalysisOverlayLayer";
import { OverlayControls } from "./overlay/OverlayControls";
import { OverlayDetailPanel } from "./overlay/OverlayDetailPanel";
import type { OverlayDrawing } from "./overlay/overlayDrawing";
import type { OverlayClick } from "./overlay/overlayHits";
import type { AnalysisOverlay } from "./overlay/useAnalysisOverlay";
import { useOverlayScene } from "./overlay/useOverlayScene";
import type { CandleHistory } from "./useCandleHistory";

/** 圖表區域的高度；載入中的佔位與圖表本身一樣高，資料到了版面不會跳動。 */
const CHART_HEIGHT_CLASSES = "h-90 sm:h-120 xl:h-140";

function ChartSkeleton() {
  return (
    <div aria-hidden="true" className="flex flex-col gap-3 px-card pb-card">
      <Skeleton className="h-5 w-72 max-w-full" />
      <Skeleton className={`w-full ${CHART_HEIGHT_CLASSES}`} />
    </div>
  );
}

type EmptyChartProps = {
  symbol: MarketSymbol;
  timeframe: Timeframe;
};

function EmptyChart({ symbol, timeframe }: EmptyChartProps) {
  return (
    <div className="flex flex-col items-start gap-1 px-card pb-card">
      <p className="font-medium text-ink">
        <span className="figure">{symbol.symbol}</span> 的{" "}
        <span className="figure">{timeframe}</span> 還沒有 K 線資料
      </p>
      <p className="text-secondary">
        到
        <Link
          className="mx-1 text-ink underline decoration-control underline-offset-4 hover:decoration-ink"
          href="/market"
        >
          資料收集
        </Link>
        建立同步工作之後，這裡才會有圖表。
      </p>
    </div>
  );
}

type HistoryStatusProps = {
  history: CandleHistory;
  firstBar: CandleBar;
};

/** 往前載入的狀態：正在載入、載入失敗（可以重試），或已經到最早的一根。 */
function HistoryStatus({ history, firstBar }: HistoryStatusProps) {
  const { view, hasEarlier, isLoadingEarlier, retryLoadEarlier } = history;

  if (isLoadingEarlier) {
    return <p role="status">正在載入更早的 K 線…</p>;
  }
  if (view.kind === "ready" && view.refreshError !== null) {
    return (
      <p className="flex flex-wrap items-center gap-x-3 text-warning" role="status">
        <span>
          無法載入更早的 K 線 <span className="figure">({view.refreshError.code})</span>
        </span>
        <Button onClick={retryLoadEarlier} variant="text">
          重試
        </Button>
      </p>
    );
  }
  if (!hasEarlier) {
    return (
      <p>
        已經是最早的資料：<span className="figure">{formatBarTime(firstBar.time)}</span>
      </p>
    );
  }
  return <p>往左捲動會載入更早的 K 線。</p>;
}

/** 尚未收盤的 K 線的文字說明；只在選擇顯示它的時候出現。 */
function UnclosedNote({ unclosedBar }: { unclosedBar: CandleBar | undefined }) {
  if (unclosedBar === undefined) {
    return <p>目前沒有尚未收盤的 K 線。</p>;
  }
  return (
    <p className="text-warning">
      琥珀色、標示「未收盤」的 K 線在最近一次同步時還沒收盤（收盤時間{" "}
      <span className="figure">{formatBarTime(unclosedBar.closeTime)}</span>
      ），數值可能還會變動；後續的分析一律只使用已收盤的 K 線。
    </p>
  );
}

type ChartNotesProps = {
  history: CandleHistory;
  bars: readonly CandleBar[];
  firstBar: CandleBar;
  includeUnclosed: boolean;
};

/** 圖表下方的說明：往前載入的狀態，以及（選擇顯示時）尚未收盤的 K 線的解釋。 */
function ChartNotes({ history, bars, firstBar, includeUnclosed }: ChartNotesProps) {
  return (
    <div className="flex flex-col gap-1 text-small text-muted">
      <HistoryStatus firstBar={firstBar} history={history} />
      {includeUnclosed && <UnclosedNote unclosedBar={bars.find((bar) => !bar.isClosed)} />}
    </div>
  );
}

type CandleChartSectionProps = {
  history: CandleHistory;
  /** 這組 K 線的分析疊加：最新完成的分析、開啟的圖層與它們的結果，以及資料集裡的 Setup。 */
  overlay: AnalysisOverlay;
  symbol: MarketSymbol;
  timeframe: Timeframe;
  includeUnclosed: boolean;
};

type LoadedChartProps = CandleChartSectionProps & {
  bars: readonly CandleBar[];
  firstBar: CandleBar;
  lastBar: CandleBar;
};

/**
 * 圖表裡的分析疊加層。element 固定下來，圖形或點選的處理換了才重新建立：
 * 游標移動只更新數值列，不需要讓圖表跟著重新渲染。
 */
function useOverlayLayer(drawing: OverlayDrawing, onPick: (click: OverlayClick) => void) {
  return useMemo(
    () => <AnalysisOverlayLayer drawing={drawing} onPick={onPick} />,
    [drawing, onPick],
  );
}

/**
 * 有 K 線時的畫面：分析圖層的開關與來源、數值列、圖表、下方的說明，以及點選之後的標記明細。
 * 游標所在的那一根與點選的位置是這裡的狀態。
 */
function LoadedChart({
  bars,
  firstBar,
  lastBar,
  history,
  overlay,
  symbol,
  timeframe,
  includeUnclosed,
}: LoadedChartProps) {
  const [hoveredBar, setHoveredBar] = useState<CandleBar | null>(null);
  const scope = useMemo(() => ({ symbol: symbol.symbol, timeframe }), [symbol.symbol, timeframe]);
  const { drawing, selection, pick } = useOverlayScene(overlay, bars, scope);
  const overlayLayer = useOverlayLayer(drawing, pick);
  const pricePrecision = resolvePricePrecision(symbol.tick_size);

  return (
    <div className="flex flex-col gap-3 px-card pb-card">
      <OverlayControls bars={bars} overlay={overlay} symbol={symbol.symbol} timeframe={timeframe} />
      <CandleLegend
        bar={hoveredBar ?? lastBar}
        isHovered={hoveredBar !== null}
        pricePrecision={pricePrecision}
        volumeUnit={symbol.base_asset}
      />
      <div className={CHART_HEIGHT_CLASSES}>
        <CandlestickChart
          bars={bars}
          label={`${symbol.symbol} ${timeframe} K 線與成交量（時間軸為 UTC）`}
          onHoverBar={setHoveredBar}
          onReachStart={history.loadEarlier}
          tickSize={symbol.tick_size}
        >
          {overlayLayer}
        </CandlestickChart>
      </div>
      <ChartNotes
        bars={bars}
        firstBar={firstBar}
        history={history}
        includeUnclosed={includeUnclosed}
      />
      <OverlayDetailPanel
        pricePrecision={pricePrecision}
        scope={scope}
        selection={selection}
        setups={overlay.setups}
        view={overlay.view}
      />
    </div>
  );
}

/**
 * 圖表區塊：依照 K 線的載入狀態顯示佔位、錯誤、沒有資料，或是數值列加上圖表與分析疊加。
 * 換了標的、時間框架或未收盤的開關時，外層會用 key 重新建立這個元件，
 * 游標與點選的狀態不會留到下一張圖。
 */
export function CandleChartSection(props: CandleChartSectionProps) {
  const { history, symbol, timeframe } = props;
  const { view } = history;

  if (view.kind === "loading") {
    return <ChartSkeleton />;
  }
  if (view.kind === "error") {
    return (
      <ErrorState
        error={view.error}
        lastSuccessAt={view.lastSuccessAt}
        onRetry={history.reload}
        title="無法取得 K 線"
      />
    );
  }
  const bars = view.data;
  const firstBar = bars[0];
  const lastBar = bars[bars.length - 1];
  if (firstBar === undefined || lastBar === undefined) {
    return <EmptyChart symbol={symbol} timeframe={timeframe} />;
  }
  return <LoadedChart {...props} bars={bars} firstBar={firstBar} lastBar={lastBar} />;
}
