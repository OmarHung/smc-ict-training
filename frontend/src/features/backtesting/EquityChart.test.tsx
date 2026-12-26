// @vitest-environment happy-dom
import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, test, vi } from "vitest";

import { EQUITY_POINTS } from "@/test/backtestFixtures";
import {
  fakeEquityCharts,
  latestFakeEquityChart,
  resetFakeEquityCharts,
} from "@/test/fakeEquityChart";

import { EquityChart, mountEquityChart } from "./EquityChart";
import { toEquitySeriesData, type EquitySeriesData } from "./equityChartData";

vi.mock("./equityChartInstance", () => import("@/test/fakeEquityChart"));

const LABEL = "純規則策略 的權益曲線與回撤";
const DATA = toEquitySeriesData(EQUITY_POINTS);

function setup(data: EquitySeriesData = DATA) {
  const view = render(<EquityChart data={data} label={LABEL} />);

  return {
    unmount: view.unmount,
    update: (next: EquitySeriesData) => view.rerender(<EquityChart data={next} label={LABEL} />),
  };
}

beforeEach(() => {
  resetFakeEquityCharts();
});

describe("mountEquityChart", () => {
  test("creates nothing when there is no container to draw in", () => {
    const onChange = vi.fn();

    const cleanup = mountEquityChart(null, onChange);

    expect(cleanup).toBeUndefined();
    expect(fakeEquityCharts()).toHaveLength(0);
    expect(onChange).not.toHaveBeenCalled();
  });

  test("reports the chart it created inside the container", () => {
    const onChange = vi.fn();
    const container = document.createElement("div");

    mountEquityChart(container, onChange);

    const chart = latestFakeEquityChart();
    expect(chart.container).toBe(container);
    expect(onChange).toHaveBeenCalledExactlyOnceWith(chart.handles);
  });

  test("removes the chart and reports that it is gone on cleanup", () => {
    const onChange = vi.fn();
    const cleanup = mountEquityChart(document.createElement("div"), onChange);
    const chart = latestFakeEquityChart();

    cleanup?.();

    expect(chart.remove).toHaveBeenCalledOnce();
    expect(onChange).toHaveBeenLastCalledWith(null);
  });
});

describe("EquityChart", () => {
  test("creates one chart inside its labelled container", () => {
    setup();

    const container = screen.getByRole("group", { name: LABEL });
    expect(fakeEquityCharts()).toHaveLength(1);
    expect(latestFakeEquityChart().container).toBe(container);
  });

  test("takes its colours and axis font from the chart canvas utilities", () => {
    setup();

    const { className } = screen.getByRole("group", { name: LABEL });
    expect(className).toContain("chart-canvas");
    expect(className).toContain("figure");
  });

  test("hands each series the data it was given", () => {
    setup();

    const chart = latestFakeEquityChart();
    expect(chart.setEquity).toHaveBeenCalledExactlyOnceWith(DATA.equity);
    expect(chart.setEquityLow).toHaveBeenCalledExactlyOnceWith(DATA.equityLow);
    expect(chart.setDrawdown).toHaveBeenCalledExactlyOnceWith(DATA.drawdown);
  });

  test("fits the whole curve into view after drawing it", () => {
    setup();

    expect(latestFakeEquityChart().fitContent).toHaveBeenCalledOnce();
  });

  test("redraws the same chart when the data changes", () => {
    const { update } = setup();
    const shorter = toEquitySeriesData(EQUITY_POINTS.slice(0, 3));

    update(shorter);

    const chart = latestFakeEquityChart();
    expect(fakeEquityCharts()).toHaveLength(1);
    expect(chart.setEquity).toHaveBeenLastCalledWith(shorter.equity);
    expect(chart.setDrawdown).toHaveBeenLastCalledWith(shorter.drawdown);
    expect(chart.fitContent).toHaveBeenCalledTimes(2);
  });

  test("does not redraw when it renders again with the same data", () => {
    const { update } = setup();

    update(DATA);

    expect(latestFakeEquityChart().setEquity).toHaveBeenCalledOnce();
  });

  test("removes the chart when it unmounts", () => {
    const { unmount } = setup();
    const chart = latestFakeEquityChart();

    unmount();

    expect(chart.remove).toHaveBeenCalledOnce();
  });
});
