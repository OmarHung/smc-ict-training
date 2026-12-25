"use client";

import { useEffect, useRef } from "react";
import type { MouseEventParams, Time } from "lightweight-charts";

import { useChartHandles } from "../chartHandles";
import { attachOverlay, type OverlayAttachment } from "./overlayAttachment";
import { toOverlayClick } from "./overlayClick";
import type { OverlayDrawing } from "./overlayDrawing";
import type { OverlayClick } from "./overlayHits";

type AnalysisOverlayLayerProps = {
  /** 要畫在圖上的圖形；沒有東西可畫時傳空的圖形，不要拿掉這個元件。 */
  drawing: OverlayDrawing;
  /** 使用者點了某一根 K 線上的某個價格。 */
  onPick: (click: OverlayClick) => void;
};

/**
 * K 線圖的分析疊加層，放在 `CandlestickChart` 的 children 裡（見 chartHandles.ts）。
 * 本身不畫任何 DOM：圖形畫在圖表的 canvas 上，這裡只負責附加、更新、拿掉，以及回報點選的位置。
 */
export function AnalysisOverlayLayer({ drawing, onPick }: AnalysisOverlayLayerProps) {
  const handles = useChartHandles();
  const attachmentRef = useRef<OverlayAttachment | null>(null);

  useEffect(() => {
    if (handles === null) {
      return;
    }
    const attachment = attachOverlay(handles);
    attachmentRef.current = attachment;
    return () => {
      attachment.detach();
      attachmentRef.current = null;
    };
  }, [handles]);

  // 排在附加之後：圖表剛建立時先附加、再畫第一批圖形；之後只有圖形換了才重畫。
  useEffect(() => {
    attachmentRef.current?.setDrawing(drawing);
  }, [handles, drawing]);

  useEffect(() => {
    if (handles === null) {
      return;
    }
    const { chart, candleSeries } = handles;
    const handleClick = (params: MouseEventParams<Time>) => {
      const click = toOverlayClick(params, (y) => candleSeries.coordinateToPrice(y));
      if (click !== null) {
        onPick(click);
      }
    };
    chart.subscribeClick(handleClick);
    return () => chart.unsubscribeClick(handleClick);
  }, [handles, onPick]);

  return null;
}
