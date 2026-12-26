// @vitest-environment happy-dom
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test, vi } from "vitest";

import {
  EXPECTED_R_VARIANT,
  IN_SAMPLE_DETAIL,
  RULE_DETAIL,
  RULE_VARIANT,
} from "@/test/backtestFixtures";

import { VariantSwitcher } from "./VariantSwitcher";

const BASELINE = "純規則策略";
const EXPECTED_R = "規則 + expected-r-lgbm v4（分數 ≥ 0）";

function radios(): HTMLInputElement[] {
  return screen.getAllByRole<HTMLInputElement>("radio");
}

describe("VariantSwitcher", () => {
  test("offers every strategy of the backtest by the name the backend gave it", () => {
    render(
      <VariantSwitcher
        onChange={vi.fn()}
        results={IN_SAMPLE_DETAIL.results}
        selected={RULE_VARIANT}
      />,
    );

    expect(screen.getByRole("region", { name: "檢視的策略 Strategy" })).toBeTruthy();
    expect(screen.getByRole("group", { name: "策略" })).toBeTruthy();
    expect(radios().map((radio) => radio.value)).toEqual(
      IN_SAMPLE_DETAIL.results.map((result) => result.variant),
    );
    expect(screen.getByRole("radio", { name: BASELINE })).toBeTruthy();
    expect(screen.getByRole("radio", { name: EXPECTED_R })).toBeTruthy();
  });

  test("marks only the strategy being viewed as selected", () => {
    render(
      <VariantSwitcher
        onChange={vi.fn()}
        results={IN_SAMPLE_DETAIL.results}
        selected={EXPECTED_R_VARIANT}
      />,
    );

    expect(radios().filter((radio) => radio.checked).map((radio) => radio.value)).toEqual([
      EXPECTED_R_VARIANT,
    ]);
  });

  test("reports the variant of the strategy that was picked", async () => {
    const onChange = vi.fn();
    render(
      <VariantSwitcher
        onChange={onChange}
        results={IN_SAMPLE_DETAIL.results}
        selected={RULE_VARIANT}
      />,
    );

    await userEvent.click(screen.getByRole("radio", { name: EXPECTED_R }));

    expect(onChange).toHaveBeenCalledTimes(1);
    expect(onChange).toHaveBeenCalledWith(EXPECTED_R_VARIANT);
  });

  test("says that everything below belongs to the selected strategy", () => {
    render(
      <VariantSwitcher onChange={vi.fn()} results={RULE_DETAIL.results} selected={RULE_VARIANT} />,
    );

    expect(
      screen.getByText("下面的績效報告、權益曲線、交易明細與分組績效，都是選到的這個策略的。"),
    ).toBeTruthy();
    expect(radios()).toHaveLength(1);
  });
});
