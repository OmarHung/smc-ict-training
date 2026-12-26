// @vitest-environment happy-dom
import { render, screen } from "@testing-library/react";
import { describe, expect, test } from "vitest";

import { NO_TRADES_RESULT, RULE_RESULT } from "@/test/backtestFixtures";

import { listBeforeCostFacts, listRatioFacts } from "./performanceFacts";
import { PerformanceFactItem, PerformanceFactList } from "./PerformanceFactList";

const LIST_NAME = "風險調整後的報酬";

/** 清單裡每一項的名稱、值與說明（沒有說明時是 null）。 */
function readFacts(listName: string): (string | null)[][] {
  const terms = Array.from(screen.getByLabelText(listName).querySelectorAll("dt"));
  return terms.map((term) => {
    const description = term.nextElementSibling;
    return [
      term.textContent,
      description?.children[0]?.textContent ?? null,
      description?.children[1]?.textContent ?? null,
    ];
  });
}

function valueElementOf(label: string): Element {
  const value = screen.getByText(label).nextElementSibling?.firstElementChild;
  if (value === null || value === undefined) {
    throw new Error(`找不到「${label}」的值`);
  }
  return value;
}

describe("PerformanceFactList", () => {
  test("names the list for assistive technology and shows each label with its value", () => {
    render(<PerformanceFactList facts={listRatioFacts(RULE_RESULT.metrics)} label={LIST_NAME} />);

    expect(readFacts(LIST_NAME)).toEqual([
      ["Sharpe", "-1.22", null],
      ["Sortino", "-1.81", null],
      ["Calmar", "-0.81", null],
    ]);
  });

  test("puts the reason right under the value it explains", () => {
    render(
      <PerformanceFactList facts={listRatioFacts(NO_TRADES_RESULT.metrics)} label={LIST_NAME} />,
    );

    expect(readFacts(LIST_NAME)).toEqual([
      ["Sharpe", "—", "每日權益沒有波動，比值沒有定義"],
      ["Sortino", "—", "沒有任何一天是虧損的，比值沒有定義"],
      ["Calmar", "—", "沒有回撤，比值沒有定義"],
    ]);
  });

  test("shows the figures in the regular ink colour by default", () => {
    render(<PerformanceFactList facts={listRatioFacts(RULE_RESULT.metrics)} label={LIST_NAME} />);

    expect(valueElementOf("Sharpe").className).toContain("text-ink");
    expect(valueElementOf("Sharpe").className).not.toContain("text-muted");
  });

  test("shows comparison figures in the muted colour, never in the profit colour", () => {
    render(
      <PerformanceFactList
        facts={listBeforeCostFacts(RULE_RESULT.metrics)}
        isMuted
        label="未扣成本的數字"
      />,
    );

    const value = valueElementOf("平均 R（未扣成本）");
    expect(value.textContent).toBe("+0.07 R");
    expect(value.className).toContain("text-muted");
    expect(value.className).not.toContain("text-positive-ink");
  });
});

describe("PerformanceFactItem", () => {
  test("shows one fact with its note inside a list", () => {
    render(
      <dl aria-label={LIST_NAME}>
        <PerformanceFactItem
          fact={{ label: "Sharpe", value: "—", note: "每日權益沒有波動，比值沒有定義" }}
        />
      </dl>,
    );

    expect(readFacts(LIST_NAME)).toEqual([["Sharpe", "—", "每日權益沒有波動，比值沒有定義"]]);
    expect(valueElementOf("Sharpe").className).toContain("text-ink");
  });
});
