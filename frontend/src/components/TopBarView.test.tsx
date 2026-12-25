// @vitest-environment happy-dom
import { render, screen, within } from "@testing-library/react";
import { describe, expect, test } from "vitest";

import { TopBarView } from "./TopBarView";

/** 取得狀態列某一格（dt 標籤所在的那一組）的內容。 */
function cell(label: string): HTMLElement {
  const group = screen.getByText(label).parentElement;
  if (group === null) {
    throw new Error(`status cell "${label}" not found`);
  }
  return group;
}

describe("TopBarView", () => {
  test("shows the overall status, environment, version and live trading flag", () => {
    render(
      <TopBarView
        environment="development"
        liveTrading="disabled"
        systemStatus="degraded"
        version="0.1.0"
      />,
    );

    expect(within(cell("系統狀態")).getByText("部分異常")).toBeTruthy();
    expect(within(cell("環境")).getByText("development")).toBeTruthy();
    expect(within(cell("版本")).getByText("0.1.0")).toBeTruthy();
    expect(screen.getByText("LIVE TRADING: DISABLED")).toBeTruthy();
  });

  test("shows dashes and an unknown flag before anything is known", () => {
    render(
      <TopBarView environment={null} liveTrading="unknown" systemStatus="checking" version={null} />,
    );

    expect(within(cell("系統狀態")).getByText("檢查中")).toBeTruthy();
    expect(within(cell("環境")).getByText("—")).toBeTruthy();
    expect(within(cell("版本")).getByText("—")).toBeTruthy();
    expect(screen.getByText("LIVE TRADING: UNKNOWN")).toBeTruthy();
    expect(screen.queryByText("LIVE TRADING: DISABLED")).toBeNull();
  });

  test("reports offline when the backend cannot be reached", () => {
    render(
      <TopBarView environment={null} liveTrading="unknown" systemStatus="offline" version={null} />,
    );

    expect(within(cell("系統狀態")).getByText("離線")).toBeTruthy();
  });
});
