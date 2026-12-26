import { describe, expect, test } from "vitest";

import {
  AXIS_TICKS,
  pickLabelledPoints,
  PLOT,
  toCurvePoints,
  toPolyline,
  toX,
  toY,
} from "./calibrationGeometry";

const BINS = [
  { count: 57, mean_predicted: 0.71, observed_rate: 0.2631578947368421 },
  { count: 58, mean_predicted: 0.0668298780812428, observed_rate: 0.16666666666666666 },
  { count: 57, mean_predicted: 0.12083363531566728, observed_rate: 0.4444444444444444 },
];

describe("toX / toY", () => {
  test("maps probability 0 and 1 to the edges of the plot", () => {
    expect(toX(0)).toBe(PLOT.left);
    expect(toX(1)).toBe(PLOT.right);
    expect(toY(0)).toBe(PLOT.bottom);
    expect(toY(1)).toBe(PLOT.top);
  });

  test("puts a higher observed rate higher on the screen", () => {
    expect(toY(0.75)).toBeLessThan(toY(0.25));
  });

  test("keeps the plot square, so the diagonal means predicted equals observed", () => {
    expect(PLOT.right - PLOT.left).toBe(PLOT.bottom - PLOT.top);
  });
});

describe("toCurvePoints", () => {
  test("orders the bins by predicted probability and keeps their numbers", () => {
    const points = toCurvePoints(BINS);

    expect(points.map((point) => point.meanPredicted)).toEqual([
      0.0668298780812428, 0.12083363531566728, 0.71,
    ]);
    expect(points[0]).toMatchObject({
      count: 58,
      observedRate: 0.16666666666666666,
      x: toX(0.0668298780812428),
      y: toY(0.16666666666666666),
    });
  });

  test("leaves out bins without a position, and keeps a missing count as unknown", () => {
    const points = toCurvePoints([
      { count: null, mean_predicted: 0.4, observed_rate: 0.5 },
      { count: 10, mean_predicted: null, observed_rate: 0.5 },
      { count: 10, mean_predicted: 0.4, observed_rate: null },
    ]);

    expect(points).toHaveLength(1);
    expect(points[0].count).toBeNull();
  });

  test("has no points when the report has no curve", () => {
    expect(toCurvePoints(null)).toEqual([]);
  });

  test("does not reorder the bins of the report", () => {
    const bins = [...BINS];

    toCurvePoints(bins);

    expect(bins).toEqual(BINS);
  });
});

describe("toPolyline", () => {
  test("joins the points in order", () => {
    const points = toCurvePoints([
      { count: 1, mean_predicted: 0, observed_rate: 0 },
      { count: 1, mean_predicted: 1, observed_rate: 1 },
    ]);

    expect(toPolyline(points)).toBe(
      `${PLOT.left},${PLOT.bottom} ${PLOT.right},${PLOT.top}`,
    );
  });
});

describe("pickLabelledPoints", () => {
  test("labels the bins that are far enough apart to be read", () => {
    const points = toCurvePoints(BINS);

    const labelled = pickLabelledPoints(points).map((point) => point.count);

    expect(labelled).toEqual([58, 57]);
  });

  test("does not label a bin whose count is unknown", () => {
    const points = toCurvePoints([{ count: null, mean_predicted: 0.4, observed_rate: 0.5 }]);

    expect(pickLabelledPoints(points)).toEqual([]);
  });
});

describe("AXIS_TICKS", () => {
  test("covers the whole probability range in even steps", () => {
    expect(AXIS_TICKS).toEqual([0, 0.25, 0.5, 0.75, 1]);
  });
});
