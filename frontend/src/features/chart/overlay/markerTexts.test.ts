import { describe, expect, test } from "vitest";

import { thinMarkerTexts } from "./markerTexts";
import type { OverlayMarker } from "./overlayDrawing";

const FONT_SIZE = 10;

function marker(time: number, text: string, patch: Partial<OverlayMarker> = {}): OverlayMarker {
  return { time, position: "aboveBar", shape: "circle", tone: "bullish", text, size: 1, textPriority: 1, ...patch };
}

function thin(markers: OverlayMarker[], spacing = 1): string[] {
  return thinMarkerTexts(markers, (time) => time * spacing, FONT_SIZE).map((entry) => entry.text);
}

describe("thinMarkerTexts", () => {
  test("keeps the more important of two crowded texts, and the newer one when they are equal", () => {
    expect(thin([marker(0, "BOS ★", { textPriority: 3 }), marker(5, "iBOS")])).toEqual(["BOS ★", ""]);
    expect(thin([marker(0, "iBOS"), marker(5, "iBOS")])).toEqual(["", "iBOS"]);
  });

  test("keeps both when they are far apart, on different sides, or on the same bar", () => {
    expect(thin([marker(0, "iBOS"), marker(5, "iBOS")], 10)).toEqual(["iBOS", "iBOS"]);
    expect(thin([marker(0, "iBOS"), marker(5, "BOS", { position: "belowBar" })])).toEqual(["iBOS", "BOS"]);
    expect(thin([marker(0, "iBOS"), marker(0, "BOS")])).toEqual(["iBOS", "BOS"]);
  });

  test("leaves the texts alone while the chart has no coordinates, and never changes its input", () => {
    const markers = [marker(0, "iBOS"), marker(5, "iBOS")];

    expect(thinMarkerTexts(markers, () => null, FONT_SIZE)).toEqual(markers);
    thin(markers);
    expect(markers.map((entry) => entry.text)).toEqual(["iBOS", "iBOS"]);
  });
});
