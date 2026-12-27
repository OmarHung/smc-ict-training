import { useMemo, useState } from "react";

import type { CandleBar } from "../candleBars";
import { createBarLookup } from "./barLookup";
import { buildOverlayDrawing, type OverlayDrawing } from "./overlayDrawing";
import { filterOverlayItems } from "./overlayFilters";
import { findOverlayHits, type OverlayClick } from "./overlayHits";
import { listOverlayItems, listSetupItems, type OverlayItem } from "./overlayItems";
import type { EvidenceScope } from "./patternEvidence";
import type { AnalysisOverlay } from "./useAnalysisOverlay";

/** 使用者點選的位置，以及那個位置上的標記。 */
export interface OverlaySelection {
  click: OverlayClick;
  hits: readonly OverlayItem[];
}

/** 圖表上要畫的圖形（分析的標記與 Setup），以及點選之後要顯示明細的標記。 */
export interface OverlayScene {
  drawing: OverlayDrawing;
  /** 還沒有點選過時為 null。 */
  selection: OverlaySelection | null;
  pick: (click: OverlayClick) => void;
}

const NO_ITEMS: readonly OverlayItem[] = [];

/**
 * 把分析結果與 Setup 對齊到載入的 K 線上：要畫的圖形與點選的命中判定用同一份標記清單，
 * 所以畫面上看得到的標記就是點得到的標記；被顯示篩選藏起來的標記兩邊都不會出現。
 * 沒有完成的分析、或結果還沒回來時，清單裡沒有分析的標記；Setup 圖層沒有開、或 Setup 還沒回來時，
 * 清單裡沒有 Setup。兩者各自獨立，Setup 排在分析的標記之後（畫在上面）。
 */
export function useOverlayScene(
  overlay: AnalysisOverlay,
  bars: readonly CandleBar[],
  scope: EvidenceScope,
): OverlayScene {
  const [click, setClick] = useState<OverlayClick | null>(null);
  const { view, setups, layers, filters, showsRates } = overlay;
  const data = view.kind === "ready" ? view.data : null;
  const loadedSetups = setups.kind === "ready" ? setups.setups : null;

  const latestPrice = bars.at(-1)?.close ?? null;

  const lookup = useMemo(() => createBarLookup(bars), [bars]);
  const analysisItems = useMemo(
    () =>
      data === null
        ? NO_ITEMS
        : filterOverlayItems(listOverlayItems(data, layers), filters, scope, latestPrice),
    [data, layers, filters, scope, latestPrice],
  );
  const items = useMemo(
    () => (loadedSetups === null ? analysisItems : [...analysisItems, ...listSetupItems(loadedSetups)]),
    [analysisItems, loadedSetups],
  );
  const drawing = useMemo(
    () => buildOverlayDrawing(items, lookup, { scope, showsRates }),
    [items, lookup, scope, showsRates],
  );
  const selection = useMemo(
    () => (click === null ? null : { click, hits: findOverlayHits(items, lookup, click) }),
    [click, items, lookup],
  );

  return { drawing, selection, pick: setClick };
}
