import { vi, type Mock } from "vitest";

import type { ChartHandles } from "@/features/chart/chartHandles";
import type { OverlayAttachment } from "@/features/chart/overlay/overlayAttachment";
import {
  EMPTY_OVERLAY_DRAWING,
  type OverlayDrawing,
} from "@/features/chart/overlay/overlayDrawing";

/**
 * `features/chart/overlay/overlayAttachment` 的測試替身：測試環境沒有 canvas，不能真的把圖形畫到圖表上。
 * 替身記錄疊加附加到哪一張圖、收到哪些圖形，以及有沒有被拿掉。
 *
 * 用法：`vi.mock("./overlay/overlayAttachment", () => import("@/test/fakeOverlayAttachment"))`
 */
export interface FakeOverlay {
  handles: ChartHandles;
  setDrawing: Mock<(drawing: OverlayDrawing) => void>;
  detach: Mock<() => void>;
}

const overlays: FakeOverlay[] = [];

/** 這個測試裡附加過的所有疊加，依附加順序。 */
export function fakeOverlays(): readonly FakeOverlay[] {
  return overlays;
}

/** 最近附加的疊加。 */
export function latestFakeOverlay(): FakeOverlay {
  const overlay = overlays[overlays.length - 1];
  if (overlay === undefined) {
    throw new Error("測試裡還沒有任何疊加附加到圖表上");
  }
  return overlay;
}

/** 目前畫在圖上的圖形：最近附加的疊加最後收到的那一批；還沒收到任何圖形時是空的。 */
export function latestDrawing(): OverlayDrawing {
  return latestFakeOverlay().setDrawing.mock.lastCall?.[0] ?? EMPTY_OVERLAY_DRAWING;
}

export function resetFakeOverlays(): void {
  overlays.length = 0;
}

export function attachOverlay(handles: ChartHandles): OverlayAttachment {
  const overlay: FakeOverlay = { handles, setDrawing: vi.fn(), detach: vi.fn() };
  overlays.push(overlay);
  return { setDrawing: overlay.setDrawing, detach: overlay.detach };
}
