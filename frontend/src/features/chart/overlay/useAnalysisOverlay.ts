import { useCallback, useMemo, useState } from "react";
import { skipToken, useQuery, useQueryClient, type UseQueryResult } from "@tanstack/react-query";

import { ANALYSIS_QUERY_KEYS } from "@/hooks/useAnalysisRuns";
import { toggleItem } from "@/lib/collections";
import {
  getDealingRanges,
  getFairValueGaps,
  getLiquidity,
  getOrderBlocks,
  getSessions,
  getStructure,
} from "@/services/analysisApi";
import { isNotFoundError, toApiError, type ApiError } from "@/services/apiError";
import type { AnalysisResult, DealingRange, ResultMeta, ResultQuery } from "@/types/analysis";
import type { Timeframe } from "@/types/market";

import type { CandleBar } from "../candleBars";
import { DEFAULT_OVERLAY_FILTERS, type OverlayFilter } from "./overlayFilters";
import type { OverlayData } from "./overlayItems";
import {
  DEFAULT_OVERLAY_LAYERS,
  listNeededSources,
  SETUP_LAYER,
  type OverlayLayer,
  type OverlaySource,
} from "./overlayLayers";
import { OVERLAY_RESULT_LIMIT, resolveOverlayWindow, type OverlayWindow } from "./overlayWindow";
import { useSetupOverlay, type SetupOverlayView } from "./useSetupOverlay";

/** 要疊加分析的是哪一組 K 線。 */
export interface OverlaySeries {
  exchange: string;
  symbol: string;
  timeframe: Timeframe;
}

/** 一個結果來源目前的狀態；只列出已開啟的圖層用得到的來源。 */
export interface OverlaySourceState {
  source: OverlaySource;
  isLoading: boolean;
  error: ApiError | null;
  /** 後端回報結果超過筆數上限，只回傳了最新的幾筆。 */
  isTruncated: boolean;
}

export type AnalysisOverlayView =
  /** 還不知道要看哪一組 K 線，或 K 線還沒載入。 */
  | { kind: "idle" }
  /** 正在找最新完成的分析。 */
  | { kind: "loading" }
  /** 這個標的 × 時間框架還沒有完成的分析；`message` 是後端的說明。 */
  | { kind: "missing"; message: string }
  | { kind: "error"; error: ApiError }
  | {
      kind: "ready";
      /** 這些結果來自哪一次分析。 */
      meta: ResultMeta;
      data: OverlayData;
      sources: readonly OverlaySourceState[];
    };

export interface AnalysisOverlay {
  view: AnalysisOverlayView;
  /**
   * Setup 圖層的狀態。Setup 來自資料集，不是來自分析，所以與 `view` 各自獨立：
   * 沒有完成的分析時它照樣可以有內容，反過來也一樣。
   */
  setups: SetupOverlayView;
  /** 目前開啟的圖層。只存在這個頁面的記憶體裡，重新整理頁面會回到預設值。 */
  layers: readonly OverlayLayer[];
  toggleLayer: (layer: OverlayLayer) => void;
  /** 目前開啟的顯示篩選。只影響已經取得的結果畫不畫，不會發出請求；同樣只存在記憶體裡。 */
  filters: readonly OverlayFilter[];
  toggleFilter: (filter: OverlayFilter) => void;
  /** 型態名稱後面要不要寫歷史成立率；關掉時仍保留 ★、☆。 */
  showsRates: boolean;
  toggleRates: () => void;
  /** 重新找一次最新完成的分析，並重新取得它的結果；Setup 圖層開著的話也一起重新取得。 */
  reload: () => void;
}

/** 只需要最新的一筆 Dealing Range。 */
const LATEST_ONLY = 1;

/** 「最新完成的分析」在這段時間內不重複查詢；分析完成或按重新整理時會被設成失效。 */
const LATEST_RUN_STALE_TIME_MS = 60_000;

type ResultFetcher<Data> = (
  query: ResultQuery,
  signal?: AbortSignal,
) => Promise<AnalysisResult<Data>>;

/**
 * 找出這個標的 × 時間框架最新完成的分析。
 * 後端沒有只回傳「是哪一次分析」的端點，所以借用 Dealing Range 的查詢：
 * 只取最後一筆，`meta` 說明是哪一次分析，內容剛好是 Premium / Discount 圖層要畫的那一筆。
 * 不自動重試：還沒有完成的分析時後端回 404，重試不會有不同的結果。
 */
function useLatestRun(series: OverlaySeries | null): UseQueryResult<AnalysisResult<DealingRange[]>> {
  const exchange = series?.exchange;
  const symbol = series?.symbol;
  const timeframe = series?.timeframe;

  return useQuery({
    queryKey: [...ANALYSIS_QUERY_KEYS.overlays, "run", exchange, symbol, timeframe],
    queryFn:
      exchange === undefined || symbol === undefined || timeframe === undefined
        ? skipToken
        : ({ signal }) =>
            getDealingRanges({ exchange, symbol, timeframe, limit: LATEST_ONLY }, signal),
    staleTime: LATEST_RUN_STALE_TIME_MS,
    retry: false,
  });
}

interface SourceResult<Data> {
  data: Data | null;
  state: OverlaySourceState;
}

/**
 * 一個結果來源的查詢；`query` 是 null（圖層沒有開、或還不知道是哪一次分析）時不發出請求。
 * 完成的分析內容不會再變，所以不會自己重新取得。視窗因為載入更早的 K 線而變大時，
 * 新的結果回來之前繼續用同一次分析的舊結果，圖上的標記不會閃一下。
 */
function useOverlaySource<Data>(
  source: OverlaySource,
  fetchResult: ResultFetcher<Data>,
  query: ResultQuery | null,
): SourceResult<Data> {
  const result = useQuery({
    queryKey: [...ANALYSIS_QUERY_KEYS.overlays, source, query],
    queryFn: query === null ? skipToken : ({ signal }) => fetchResult(query, signal),
    placeholderData: (previous) =>
      previous !== undefined && previous.meta.run_id === query?.runId ? previous : undefined,
    staleTime: Number.POSITIVE_INFINITY,
    retry: false,
  });

  return {
    data: result.data?.data ?? null,
    state: {
      source,
      isLoading: result.isFetching,
      error: result.error === null ? null : toApiError(result.error),
      isTruncated: result.data?.meta.truncated ?? false,
    },
  };
}

/** 已開啟的圖層需要的結果；`base` 是 null 時（還不知道是哪一次分析）全部不查詢。 */
function useOverlaySources(base: ResultQuery | null, layers: readonly OverlayLayer[]) {
  const needed = listNeededSources(layers);
  const queryFor = (source: OverlaySource) => (needed.includes(source) ? base : null);
  const structure = useOverlaySource("structure", getStructure, queryFor("structure"));
  const fairValueGaps = useOverlaySource("fvg", getFairValueGaps, queryFor("fvg"));
  const orderBlocks = useOverlaySource("orderBlocks", getOrderBlocks, queryFor("orderBlocks"));
  const liquidity = useOverlaySource("liquidity", getLiquidity, queryFor("liquidity"));
  const sessions = useOverlaySource("sessions", getSessions, queryFor("sessions"));
  const states = [
    structure.state,
    fairValueGaps.state,
    orderBlocks.state,
    liquidity.state,
    sessions.state,
  ];

  return {
    structure: structure.data,
    fairValueGaps: fairValueGaps.data,
    orderBlocks: orderBlocks.data,
    liquidity: liquidity.data,
    sessions: sessions.data,
    states: states.filter((state) => needed.includes(state.source)),
  };
}

/** 圖層與篩選的開關。 */
function useOverlaySwitches() {
  const [layers, setLayers] = useState<readonly OverlayLayer[]>(DEFAULT_OVERLAY_LAYERS);
  const [filters, setFilters] = useState<readonly OverlayFilter[]>(DEFAULT_OVERLAY_FILTERS);
  const [showsRates, setShowsRates] = useState(true);
  const toggleLayer = useCallback((layer: OverlayLayer) => {
    setLayers((current) => toggleItem(current, layer));
  }, []);
  const toggleFilter = useCallback((filter: OverlayFilter) => {
    setFilters((current) => toggleItem(current, filter));
  }, []);

  const toggleRates = useCallback(() => setShowsRates((current) => !current), []);

  return { layers, toggleLayer, filters, toggleFilter, showsRates, toggleRates };
}

/**
 * 各個結果查詢共用的條件：同一次分析、只限已經載入的 K 線。
 * 還不知道是哪一組 K 線、哪一次分析時回傳 null，不發出請求。
 */
function toBaseQuery(
  series: OverlaySeries | null,
  window: OverlayWindow | null,
  runId: string | undefined,
): ResultQuery | null {
  if (series === null || window === null || runId === undefined) {
    return null;
  }
  return {
    exchange: series.exchange,
    symbol: series.symbol,
    timeframe: series.timeframe,
    runId,
    start: window.start,
    end: window.end,
    limit: OVERLAY_RESULT_LIMIT,
  };
}

/**
 * 重新整理失敗時不沿用先前的內容：疊加宣稱的是「最新完成的分析」，
 * 不能把可能已經過時的結果當成現況畫在圖上。
 */
function toOverlayView(
  run: UseQueryResult<AnalysisResult<DealingRange[]>>,
  data: OverlayData,
  sources: readonly OverlaySourceState[],
): AnalysisOverlayView {
  if (run.error !== null) {
    const error = toApiError(run.error);
    return isNotFoundError(error) ? { kind: "missing", message: error.message } : { kind: "error", error };
  }
  if (run.data === undefined) {
    return { kind: "loading" };
  }
  return { kind: "ready", meta: run.data.meta, data, sources };
}

/**
 * K 線圖上的分析疊加：讀取這個標的 × 時間框架最新完成的分析，範圍只限已經載入的 K 線。
 * 每個結果查詢都指定那一次分析，各圖層的內容才會來自同一次分析。
 * Setup 圖層另外從資料集讀取（`useSetupOverlay`），開了才會發出請求。
 *
 * @param series 還不知道要看哪一組 K 線時傳 null，不會發出請求
 * @param bars 已經載入的 K 線，由舊到新；還沒有 K 線時不會發出請求
 */
export function useAnalysisOverlay(
  series: OverlaySeries | null,
  bars: readonly CandleBar[],
): AnalysisOverlay {
  const queryClient = useQueryClient();
  const switches = useOverlaySwitches();
  const window = useMemo(() => resolveOverlayWindow(bars), [bars]);
  const target = window === null ? null : series;
  const run = useLatestRun(target);
  const base = toBaseQuery(target, window, run.data?.meta.run_id);
  const { structure, fairValueGaps, orderBlocks, liquidity, sessions, states } = useOverlaySources(
    base,
    switches.layers,
  );
  const ranges = run.data?.data;
  const dealingRange = ranges === undefined ? null : (ranges[ranges.length - 1] ?? null);
  const data = useMemo<OverlayData>(
    () => ({ structure, fairValueGaps, orderBlocks, liquidity, dealingRange, sessions }),
    [structure, fairValueGaps, orderBlocks, liquidity, dealingRange, sessions],
  );
  const setups = useSetupOverlay(target, window, switches.layers.includes(SETUP_LAYER));
  // Setup 的查詢也在這個 prefix 底下，所以重新讀取時會一起重新取得。
  const reload = useCallback(() => {
    void queryClient.invalidateQueries({ queryKey: ANALYSIS_QUERY_KEYS.overlays });
  }, [queryClient]);

  return {
    view: target === null ? { kind: "idle" } : toOverlayView(run, data, states),
    setups,
    ...switches,
    reload,
  };
}
