import { describe, expect, test } from "vitest";

import {
  CANDLES_START_MS,
  CLOSED_CANDLES,
  makeHourlyCandles,
  UNCLOSED_CANDLE,
} from "@/test/marketFixtures";

import { getEarlierCursor, mergeCandlePages, toCandleBar } from "./candleBars";

const START_SECONDS = CANDLES_START_MS / 1000;
const HOUR_SECONDS = 3600;

describe("toCandleBar", () => {
  test("keeps the values and turns the times into utc epoch seconds", () => {
    expect(toCandleBar(CLOSED_CANDLES[0])).toEqual({
      time: START_SECONDS,
      closeTime: START_SECONDS + HOUR_SECONDS,
      open: 49_000,
      high: 49_030,
      low: 48_980,
      close: 49_005,
      volume: 100,
      isClosed: true,
    });
  });

  test("reads a time with an offset as the same instant", () => {
    const candle = { ...CLOSED_CANDLES[0], open_time: "2026-12-25T20:00:00+08:00" };

    expect(toCandleBar(candle).time).toBe(START_SECONDS);
  });

  test("carries over that a candle has not closed", () => {
    expect(toCandleBar(UNCLOSED_CANDLE).isClosed).toBe(false);
  });
});

describe("mergeCandlePages", () => {
  test("joins the pages into one series from oldest to newest", () => {
    const newest = makeHourlyCandles(2, CANDLES_START_MS + 2 * HOUR_SECONDS * 1000);
    const older = makeHourlyCandles(2, CANDLES_START_MS);

    const times = mergeCandlePages([newest, older]).map((bar) => bar.time);

    expect(times).toEqual([0, 1, 2, 3].map((hour) => START_SECONDS + hour * HOUR_SECONDS));
  });

  test("keeps one bar per open time, taking the copy from the newer page", () => {
    const [first, second] = makeHourlyCandles(2);
    const staleCopy = { ...second, close: 1, is_closed: false };

    const bars = mergeCandlePages([[second], [first, staleCopy]]);

    expect(bars).toHaveLength(2);
    expect(bars[1]).toMatchObject({ close: second.close, isClosed: true });
  });

  test("is empty when the series has no candles", () => {
    expect(mergeCandlePages([[]])).toEqual([]);
    expect(mergeCandlePages([])).toEqual([]);
  });

  test("leaves the pages it was given untouched", () => {
    const pages = [makeHourlyCandles(1, CANDLES_START_MS + HOUR_SECONDS * 1000), makeHourlyCandles(1)];
    const snapshot = structuredClone(pages);

    mergeCandlePages(pages);

    expect(pages).toEqual(snapshot);
  });
});

describe("getEarlierCursor", () => {
  test("uses the open time of the oldest candle as the next upper bound", () => {
    const page = makeHourlyCandles(3);

    expect(getEarlierCursor(page, 3)).toBe(page[0].open_time);
  });

  test("stops when the backend returned less than a full page", () => {
    expect(getEarlierCursor(makeHourlyCandles(2), 3)).toBeUndefined();
  });

  test("stops when the page is empty", () => {
    expect(getEarlierCursor([], 3)).toBeUndefined();
    expect(getEarlierCursor([], 0)).toBeUndefined();
  });
});
