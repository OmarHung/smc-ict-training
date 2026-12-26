// @vitest-environment happy-dom
import { render, screen, within } from "@testing-library/react";
import { describe, expect, test } from "vitest";

import { RAW_WAIT_SIGNAL_DETAIL, SIGNAL_DETAIL } from "@/test/paperFixtures";
import { paperSignalDetailSchema } from "@/types/paperTrading";

import { SignalEvidence } from "./SignalEvidence";

const WAIT_SIGNAL = paperSignalDetailSchema.parse(RAW_WAIT_SIGNAL_DETAIL);

function facts(): Record<string, string | null | undefined> {
  return Object.fromEntries(
    screen.getAllByRole("term").map((term) => [term.textContent, term.nextElementSibling?.textContent]),
  );
}

function checks(label: string): (string | null)[] {
  return within(screen.getByRole("list", { name: label }))
    .getAllByRole("listitem")
    .map((item) => item.textContent);
}

describe("SignalEvidence", () => {
  test("shows what was decided and how large the order was", () => {
    render(<SignalEvidence signal={SIGNAL_DETAIL} />);

    expect(facts()).toMatchObject({
      決定: "買進 Buy",
      "規則引擎的判定 setup_status": "valid",
      "Setup 成立時間": "2026-01-15 19:15 UTC",
      "Setup 到期時間": "2026-01-15 20:00 UTC",
      口數: "62.16",
      名目金額: "20,435.16",
      保證金: "6,811.72",
      "打到停損的虧損（含預估成本）": "88.95",
      風險預算: "100.00",
      模型分數: "—",
      給分的模型: "—",
    });
  });

  test("lists every decision check with whether it passed and why", () => {
    render(<SignalEvidence signal={SIGNAL_DETAIL} />);

    expect(checks("決策的檢查")).toEqual([
      "通過規則引擎的判定規則引擎判定 Setup 成立",
      "通過風險報酬比風險報酬比 2.00 ≥ 1.50",
    ]);
  });

  test("lists every risk limit check with its scope", () => {
    render(<SignalEvidence signal={SIGNAL_DETAIL} />);

    expect(checks("風險限制的檢查")).toEqual(["通過同時持有的部位上限account持有 0 個部位，上限 3"]);
  });

  test("shows which check stopped a signal that was not taken", () => {
    render(<SignalEvidence signal={WAIT_SIGNAL} />);

    expect(facts()).toMatchObject({
      決定: "等待 Wait：風險限制：同時持有的部位達到上限",
      口數: "—",
      名目金額: "—",
      保證金: "—",
    });
    expect(checks("風險限制的檢查")).toEqual(["沒過同時持有的部位上限account持有 3 個部位，上限 3"]);
  });

  test("marks a failed check in amber and a passed one in a neutral colour, never green or red", () => {
    const { container } = render(<SignalEvidence signal={WAIT_SIGNAL} />);

    expect(screen.getByText("沒過").className).toContain("text-warning");
    expect(screen.getByText("通過").className).toContain("text-secondary");
    expect(container.querySelector(".text-positive-ink, .text-negative")).toBeNull();
  });

  test("says so when a stored check has no result and shows what is there", () => {
    const signal = paperSignalDetailSchema.parse({
      ...RAW_WAIT_SIGNAL_DETAIL,
      checks: [{ name: "stop_loss" }],
    });
    render(<SignalEvidence signal={signal} />);

    expect(checks("決策的檢查")).toEqual(["沒有記錄停損距離"]);
  });

  test("says so when no checks were recorded", () => {
    const signal = paperSignalDetailSchema.parse({
      ...RAW_WAIT_SIGNAL_DETAIL,
      checks: [],
      risk_checks: [],
    });
    render(<SignalEvidence signal={signal} />);

    expect(screen.getByText("沒有記錄決策的檢查。")).toBeTruthy();
    expect(screen.getByText("沒有記錄風險限制的檢查。")).toBeTruthy();
  });

  test("shows the rule engine's output for the setup", () => {
    render(<SignalEvidence signal={SIGNAL_DETAIL} />);

    expect(screen.getByRole("heading", { name: "進場當下的 Setup 依據" })).toBeTruthy();
    expect(facts()).toMatchObject({ "Setup 類型": "silver_bullet", 風險報酬比: "2.00" });
  });

  test("lists the features the model saw as they were recorded", () => {
    render(<SignalEvidence signal={SIGNAL_DETAIL} />);

    expect(facts()).toMatchObject({
      atr_pct: "0.3027",
      htf_bias: "bullish",
      session_ny_pm: "是",
      missing_feature: "—",
    });
  });

  test("says so when no features were recorded", () => {
    render(<SignalEvidence signal={WAIT_SIGNAL} />);

    expect(screen.getByText("沒有記錄決策當下的特徵。")).toBeTruthy();
  });
});
