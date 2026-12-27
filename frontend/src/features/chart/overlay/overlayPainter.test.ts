import { describe, expect, test } from "vitest";

import type { OverlayLayout, PixelRect, PixelSegment } from "./overlayLayout";
import { paintOverlay, type OverlayPaint } from "./overlayPainter";

const PAINT: OverlayPaint = {
  colors: {
    bullish: "#2ebd85",
    bearish: "#f6465d",
    neutral: "#bdbdc0",
    session: "#6f8fd8",
    killzone: "#a884d9",
    macro: "#4fb0c6",
    entry: "#bdbdc0",
    stopLoss: "#f6465d",
    takeProfit: "#2ebd85",
  },
  fontFamily: "monospace",
  fontSize: 12,
};

const PANE_WIDTH = 400;

const RECT: PixelRect = {
  left: 96,
  right: 124,
  top: 980,
  bottom: 1000,
  tone: "bearish",
  fillAlpha: 0.5,
  outline: "dashed",
  label: "IFVG",
  labelPosition: "top",
};

const SEGMENT: PixelSegment = {
  left: 106,
  right: 124,
  y: 960,
  tone: "neutral",
  style: "dotted",
  label: "HH",
};

/** 把畫到 canvas 上的每個動作，連同當下的樣式，記成一行文字。 */
function createRecordingContext() {
  const operations: string[] = [];
  const state = { fillStyle: "", strokeStyle: "", font: "", textBaseline: "", textAlign: "", lineWidth: 0 };
  let dash: number[] = [];
  const context = {
    ...state,
    save: () => operations.push("save"),
    restore: () => operations.push("restore"),
    setLineDash: (segments: number[]) => {
      dash = segments;
    },
    fillRect(x: number, y: number, width: number, height: number) {
      operations.push(`fillRect ${x},${y},${width},${height} ${this.fillStyle}`);
    },
    strokeRect(x: number, y: number, width: number, height: number) {
      operations.push(`strokeRect ${x},${y},${width},${height} ${this.strokeStyle} [${dash}]`);
    },
    beginPath: () => undefined,
    measureText: (text: string) => ({ width: text.length * 7 }),
    moveTo: (x: number, y: number) => operations.push(`moveTo ${x},${y}`),
    lineTo: (x: number, y: number) => operations.push(`lineTo ${x},${y}`),
    stroke() {
      operations.push(`stroke ${this.strokeStyle} [${dash}]`);
    },
    fillText(text: string, x: number, y: number) {
      operations.push(`fillText ${text} ${x},${y} ${this.fillStyle} ${this.textAlign}/${this.textBaseline}`);
    },
  };
  return { context: context as unknown as CanvasRenderingContext2D, operations, raw: context };
}

function paint(layout: Partial<OverlayLayout>) {
  const recording = createRecordingContext();
  paintOverlay(recording.context, { rects: [], segments: [], ...layout }, PAINT, PANE_WIDTH);
  return recording;
}

describe("paintOverlay", () => {
  test("leaves the canvas state as it found it", () => {
    const { operations } = paint({});

    expect(operations).toEqual(["save", "restore"]);
  });

  test("uses the font of the chart for the labels", () => {
    const { raw } = paint({});

    expect(raw.font).toBe("12px monospace");
  });

  test("fills a zone in the colour of its direction, outlines it and labels it inside its corner", () => {
    const { operations } = paint({ rects: [RECT] });

    expect(operations).toEqual([
      "save",
      "fillRect 96,980,28,20 #f6465d80",
      "strokeRect 96.5,980.5,27,19 #f6465db3 [4,3]",
      "fillText IFVG 99,983 #f6465de6 left/top",
      "restore",
    ]);
  });

  test("draws no outline for a zone without one", () => {
    const { operations } = paint({ rects: [{ ...RECT, outline: null }] });

    expect(operations.some((operation) => operation.startsWith("strokeRect"))).toBe(false);
  });

  test("keeps the label on screen when the zone starts to the left of the chart", () => {
    const { operations } = paint({ rects: [{ ...RECT, left: -200 }] });

    expect(operations).toContain("fillText IFVG 3,983 #f6465de6 left/top");
  });

  test("leaves out the label of a zone too narrow to hold it", () => {
    const { operations } = paint({ rects: [{ ...RECT, right: 104 }] });

    expect(operations.some((operation) => operation.startsWith("fillText"))).toBe(false);
  });

  test("writes the label above the box when asked to, so a box of the same size keeps its own label readable", () => {
    const { operations } = paint({ rects: [{ ...RECT, tone: "session", labelPosition: "above" }] });

    expect(operations).toContain("fillText IFVG 99,977 #6f8fd8e6 left/bottom");
  });

  test("writes the label inside the bottom edge when asked to", () => {
    const { operations } = paint({ rects: [{ ...RECT, tone: "macro", labelPosition: "bottom" }] });

    expect(operations).toContain("fillText IFVG 99,997 #4fb0c6e6 left/bottom");
  });

  test("writes the label at the right end when asked to, and keeps it on screen", () => {
    const { operations } = paint({
      rects: [
        { ...RECT, labelPosition: "topRight" },
        { ...RECT, right: 900, top: 100, bottom: 120, labelPosition: "topRight" },
      ],
    });

    expect(operations).toContain("fillText IFVG 121,983 #f6465de6 right/top");
    expect(operations).toContain("fillText IFVG 397,103 #f6465de6 right/top");
  });

  test("keeps one of two overlapping labels: the level first, then the zone that stands out most", () => {
    const faint = { ...RECT, label: "OB", fillAlpha: 0.1 };
    const strong = { ...RECT, label: "FVG", top: 985 };
    const labels = (layout: Partial<OverlayLayout>) =>
      paint(layout).operations.filter((operation) => operation.startsWith("fillText"));

    expect(labels({ rects: [faint, strong] })).toEqual(["fillText FVG 99,988 #f6465de6 left/top"]);
    expect(labels({ rects: [strong], segments: [{ ...SEGMENT, y: 1003 }] })).toEqual([
      "fillText HH 121,1000 #bdbdc0e6 right/bottom",
    ]);
  });

  test("still shows a zone thinner than a pixel", () => {
    const { operations } = paint({ rects: [{ ...RECT, bottom: 980.2, outline: null, label: "" }] });

    expect(operations).toContain("fillRect 96,980,28,1 #f6465d80");
  });

  test("draws a level as a crisp line in its own line style, labelled above its right end", () => {
    const { operations } = paint({ segments: [SEGMENT] });

    expect(operations).toEqual([
      "save",
      "moveTo 106,960.5",
      "lineTo 124,960.5",
      "stroke #bdbdc0cc [1,3]",
      "fillText HH 121,957 #bdbdc0e6 right/bottom",
      "restore",
    ]);
  });

  test.each([
    ["solid", "[]"],
    ["dashed", "[4,3]"],
  ] as const)("draws a %s line", (style, dash) => {
    const { operations } = paint({ segments: [{ ...SEGMENT, style, label: "" }] });

    expect(operations).toEqual(["save", "moveTo 106,960.5", "lineTo 124,960.5", `stroke #bdbdc0cc ${dash}`, "restore"]);
  });
});
