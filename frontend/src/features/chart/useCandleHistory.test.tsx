// @vitest-environment happy-dom
import { act, renderHook, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";

import { buildCandlesPath } from "@/services/marketApi";
import { CANDLES_START_MS, makeHourlyCandles } from "@/test/marketFixtures";
import { createQueryTestContext } from "@/test/renderWithProviders";
import {
  BACKEND_UNREACHABLE_RESPONSE,
  countRequests,
  stubBackend,
  successResponse,
} from "@/test/stubBackend";

import { CANDLE_PAGE_SIZE, useCandleHistory, type CandleSelection } from "./useCandleHistory";

const MS_PER_HOUR = 3_600_000;

const SELECTION: CandleSelection = {
  exchange: "okx",
  symbol: "BTC-USDT-SWAP",
  timeframe: "1H",
  includeUnclosed: false,
};

/** 最新的一頁：剛好一整頁，代表後端可能還有更早的資料。 */
const NEWEST_PAGE = makeHourlyCandles(CANDLE_PAGE_SIZE, CANDLES_START_MS);
/** 更早的一頁：不到一整頁，代表已經到最早的一根。 */
const EARLIER_PAGE = makeHourlyCandles(5, CANDLES_START_MS - 5 * MS_PER_HOUR);

const QUERY = { ...SELECTION, limit: CANDLE_PAGE_SIZE };
const NEWEST_PATH = buildCandlesPath(QUERY);
const EARLIER_PATH = buildCandlesPath({ ...QUERY, end: NEWEST_PAGE[0].open_time });

function renderHistory(selection: CandleSelection | null = SELECTION) {
  const { wrapper } = createQueryTestContext();

  return renderHook(({ current }) => useCandleHistory(current), {
    initialProps: { current: selection },
    wrapper,
  });
}

function loadedBarCount(view: ReturnType<typeof useCandleHistory>["view"]): number | null {
  return view.kind === "ready" ? view.data.length : null;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("useCandleHistory", () => {
  test("requests nothing until a symbol is known", () => {
    const fetchMock = stubBackend({});

    const { result } = renderHistory(null);

    expect(result.current.view).toEqual({ kind: "loading" });
    expect(fetchMock).not.toHaveBeenCalled();
  });

  test("loads the newest page first, without giving a range", async () => {
    const fetchMock = stubBackend({ [NEWEST_PATH]: successResponse(NEWEST_PAGE) });

    const { result } = renderHistory();
    await waitFor(() => expect(result.current.view.kind).toBe("ready"));

    expect(fetchMock.mock.calls.map(([path]) => path)).toEqual([NEWEST_PATH]);
    expect(NEWEST_PATH).not.toContain("end=");
    expect(NEWEST_PATH).not.toContain("include_unclosed");
    expect(loadedBarCount(result.current.view)).toBe(CANDLE_PAGE_SIZE);
    expect(result.current.hasEarlier).toBe(true);
  });

  test("asks for unclosed candles only when the selection wants them", async () => {
    const path = buildCandlesPath({ ...QUERY, includeUnclosed: true });
    const fetchMock = stubBackend({ [path]: successResponse(NEWEST_PAGE) });

    const { result } = renderHistory({ ...SELECTION, includeUnclosed: true });
    await waitFor(() => expect(result.current.view.kind).toBe("ready"));

    expect(fetchMock.mock.calls[0][0]).toContain("include_unclosed=true");
  });

  test("loads the page before the oldest candle and puts it in front", async () => {
    const fetchMock = stubBackend({
      [NEWEST_PATH]: successResponse(NEWEST_PAGE),
      [EARLIER_PATH]: successResponse(EARLIER_PAGE),
    });
    const { result } = renderHistory();
    await waitFor(() => expect(result.current.view.kind).toBe("ready"));

    act(() => result.current.loadEarlier());
    await waitFor(() => expect(loadedBarCount(result.current.view)).toBe(CANDLE_PAGE_SIZE + 5));

    expect(countRequests(fetchMock, EARLIER_PATH)).toBe(1);
    const bars = result.current.view.kind === "ready" ? result.current.view.data : [];
    expect(bars[0].time).toBe((CANDLES_START_MS - 5 * MS_PER_HOUR) / 1000);
    expect(bars.every((bar, index) => index === 0 || bar.time > bars[index - 1].time)).toBe(true);
  });

  test("stops asking once the backend returns less than a full page", async () => {
    const fetchMock = stubBackend({
      [NEWEST_PATH]: successResponse(NEWEST_PAGE),
      [EARLIER_PATH]: successResponse(EARLIER_PAGE),
    });
    const { result } = renderHistory();
    await waitFor(() => expect(result.current.view.kind).toBe("ready"));
    act(() => result.current.loadEarlier());
    await waitFor(() => expect(result.current.hasEarlier).toBe(false));

    act(() => result.current.loadEarlier());

    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  test("has nothing earlier when the newest page is already short", async () => {
    const fetchMock = stubBackend({ [NEWEST_PATH]: successResponse(EARLIER_PAGE) });
    const { result } = renderHistory();
    await waitFor(() => expect(result.current.view.kind).toBe("ready"));

    act(() => result.current.loadEarlier());

    expect(result.current.hasEarlier).toBe(false);
    expect(fetchMock).toHaveBeenCalledOnce();
  });

  test("reports an empty series as loaded with no bars", async () => {
    stubBackend({ [NEWEST_PATH]: successResponse([]) });

    const { result } = renderHistory();
    await waitFor(() => expect(result.current.view.kind).toBe("ready"));

    expect(loadedBarCount(result.current.view)).toBe(0);
    expect(result.current.hasEarlier).toBe(false);
  });

  test("reports the error when the first page cannot be loaded, and reloads on request", async () => {
    const routes = { [NEWEST_PATH]: BACKEND_UNREACHABLE_RESPONSE };
    stubBackend(routes);
    const { result } = renderHistory();
    await waitFor(() => expect(result.current.view.kind).toBe("error"));
    expect(result.current.view).toMatchObject({ error: { code: "BACKEND_UNREACHABLE" } });

    routes[NEWEST_PATH] = successResponse(NEWEST_PAGE);
    act(() => result.current.reload());

    await waitFor(() => expect(loadedBarCount(result.current.view)).toBe(CANDLE_PAGE_SIZE));
  });

  test("keeps the loaded candles when an earlier page fails, and retries only when asked", async () => {
    const routes = {
      [NEWEST_PATH]: successResponse(NEWEST_PAGE),
      [EARLIER_PATH]: BACKEND_UNREACHABLE_RESPONSE,
    };
    const fetchMock = stubBackend(routes);
    const { result } = renderHistory();
    await waitFor(() => expect(result.current.view.kind).toBe("ready"));

    act(() => result.current.loadEarlier());
    await waitFor(() =>
      expect(result.current.view).toMatchObject({ refreshError: { code: "BACKEND_UNREACHABLE" } }),
    );
    expect(loadedBarCount(result.current.view)).toBe(CANDLE_PAGE_SIZE);

    // 捲動造成的自動載入不會在失敗之後一直重打。
    act(() => result.current.loadEarlier());
    expect(countRequests(fetchMock, EARLIER_PATH)).toBe(1);

    routes[EARLIER_PATH] = successResponse(EARLIER_PAGE);
    act(() => result.current.retryLoadEarlier());
    await waitFor(() => expect(loadedBarCount(result.current.view)).toBe(CANDLE_PAGE_SIZE + 5));
    expect(countRequests(fetchMock, EARLIER_PATH)).toBe(2);
  });

  test("drops the earlier pages and fetches the newest page again on reload", async () => {
    const fetchMock = stubBackend({
      [NEWEST_PATH]: successResponse(NEWEST_PAGE),
      [EARLIER_PATH]: successResponse(EARLIER_PAGE),
    });
    const { result } = renderHistory();
    await waitFor(() => expect(result.current.view.kind).toBe("ready"));
    act(() => result.current.loadEarlier());
    await waitFor(() => expect(loadedBarCount(result.current.view)).toBe(CANDLE_PAGE_SIZE + 5));

    act(() => result.current.reload());

    await waitFor(() => expect(countRequests(fetchMock, NEWEST_PATH)).toBe(2));
    await waitFor(() => expect(loadedBarCount(result.current.view)).toBe(CANDLE_PAGE_SIZE));
    expect(countRequests(fetchMock, EARLIER_PATH)).toBe(1);
  });

  test("loads a different series when the selection changes", async () => {
    const dailyPath = buildCandlesPath({ ...QUERY, timeframe: "1D" });
    const fetchMock = stubBackend({
      [NEWEST_PATH]: successResponse(NEWEST_PAGE),
      [dailyPath]: successResponse(EARLIER_PAGE),
    });
    const { result, rerender } = renderHistory();
    await waitFor(() => expect(result.current.view.kind).toBe("ready"));

    rerender({ current: { ...SELECTION, timeframe: "1D" } });

    await waitFor(() => expect(loadedBarCount(result.current.view)).toBe(5));
    expect(countRequests(fetchMock, dailyPath)).toBe(1);
  });
});
