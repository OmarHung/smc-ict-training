// @vitest-environment happy-dom
import { render, screen, within } from "@testing-library/react";
import { describe, expect, test } from "vitest";

import {
  ACTIVE_DETAIL,
  CALIBRATION_NOTE,
  CLASSIFICATION_DETAIL,
  REGRESSION_DETAIL,
  TEST_SAMPLE_WARNING,
} from "@/test/trainingFixtures";
import type { ModelDetail } from "@/types/training";

import { ModelVerdict } from "./ModelVerdict";

function listItems(label: string): (string | null)[] {
  return within(screen.getByRole("list", { name: label }))
    .getAllByRole("listitem")
    .map((item) => item.textContent);
}

describe("ModelVerdict", () => {
  test("says outright that the model does not beat the baseline and shows the backend's summary as written", () => {
    render(<ModelVerdict model={CLASSIFICATION_DETAIL} />);

    expect(screen.getByText("沒有比基準好")).toBeTruthy();
    expect(screen.queryByText("比基準好")).toBeNull();
    expect(screen.getByText(CLASSIFICATION_DETAIL.summary)).toBeTruthy();
  });

  test("lists every warning of the report as written, under a visible warning heading", () => {
    render(<ModelVerdict model={CLASSIFICATION_DETAIL} />);

    expect(screen.getByText("警告")).toBeTruthy();
    expect(listItems("評估報告的警告")).toEqual([TEST_SAMPLE_WARNING]);
  });

  test("lists every note of the report as written", () => {
    render(<ModelVerdict model={CLASSIFICATION_DETAIL} />);

    expect(listItems("評估報告的說明")).toEqual([CALIBRATION_NOTE]);
  });

  test("says the model beats the baseline only when the backend says so, and that there are no warnings", () => {
    render(<ModelVerdict model={ACTIVE_DETAIL} />);

    expect(screen.getByText("比基準好")).toBeTruthy();
    expect(screen.getByText("評估報告沒有警告。")).toBeTruthy();
    expect(screen.queryByRole("list", { name: "評估報告的警告" })).toBeNull();
  });

  test("says the model is worse than the baseline when the whole interval is below zero", () => {
    const worse: ModelDetail = {
      ...CLASSIFICATION_DETAIL,
      headline: {
        ...ACTIVE_DETAIL.headline!,
        improvement: { mean: -0.05, low: -0.09, high: -0.01 },
      },
    };

    render(<ModelVerdict model={worse} />);

    expect(screen.getByText("比基準差")).toBeTruthy();
  });

  test("shows no list of notes when the report has none", () => {
    render(<ModelVerdict model={REGRESSION_DETAIL} />);

    expect(screen.queryByRole("list", { name: "評估報告的說明" })).toBeNull();
    expect(screen.getByText(REGRESSION_DETAIL.summary)).toBeTruthy();
  });

  test("says there is no data when the report has no warnings or notes fields", () => {
    const bare: ModelDetail = {
      ...CLASSIFICATION_DETAIL,
      report: { verdict: null, warnings: null, notes: null },
    };

    render(<ModelVerdict model={bare} />);

    expect(screen.getByText("評估報告沒有警告的欄位（沒有資料）。")).toBeTruthy();
    expect(screen.getByText("評估報告沒有說明的欄位（沒有資料）。")).toBeTruthy();
  });
});
