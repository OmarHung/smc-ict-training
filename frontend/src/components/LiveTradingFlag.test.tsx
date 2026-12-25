// @vitest-environment happy-dom
import { render, screen } from "@testing-library/react";
import { describe, expect, test } from "vitest";

import { BACKEND_UNREACHABLE, SYSTEM_INFO } from "@/test/fixtures";

import { LiveTradingFlag, resolveLiveTradingState } from "./LiveTradingFlag";

describe("resolveLiveTradingState", () => {
  test("is disabled when the backend reports live trading off", () => {
    const view = { kind: "ready", data: SYSTEM_INFO, refreshError: null } as const;

    expect(resolveLiveTradingState(view)).toBe("disabled");
  });

  test("is enabled when the backend reports live trading on", () => {
    const data = { ...SYSTEM_INFO, live_trading_enabled: true };

    expect(resolveLiveTradingState({ kind: "ready", data, refreshError: null })).toBe("enabled");
  });

  test.each([
    ["loading", { kind: "loading" } as const],
    ["an error", { kind: "error", error: BACKEND_UNREACHABLE, lastSuccessAt: null } as const],
  ])("is unknown, never disabled, during %s", (_label, view) => {
    expect(resolveLiveTradingState(view)).toBe("unknown");
  });
});

describe("LiveTradingFlag", () => {
  test.each([
    ["disabled", "LIVE TRADING: DISABLED"],
    ["enabled", "LIVE TRADING: ENABLED"],
    ["unknown", "LIVE TRADING: UNKNOWN"],
  ] as const)("spells out the %s state", (state, text) => {
    render(<LiveTradingFlag state={state} />);

    expect(screen.getByText(text)).toBeTruthy();
  });

  test("raises the enabled state with the negative tone", () => {
    render(<LiveTradingFlag state="enabled" />);

    expect(screen.getByText("LIVE TRADING: ENABLED").className).toContain("text-negative");
  });
});
