// @vitest-environment happy-dom
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test } from "vitest";

import { CLASSIFICATION_DETAIL, NON_CAUSAL_NOTE, REGRESSION_DETAIL } from "@/test/trainingFixtures";
import type { Explanation, FeatureImportance, ModelDetail } from "@/types/training";

import { ModelExplanationPanel } from "./ModelExplanationPanel";

function withExplanation(patch: Partial<Explanation>): ModelDetail {
  return {
    ...CLASSIFICATION_DETAIL,
    explanation: { ...CLASSIFICATION_DETAIL.explanation, ...patch },
  };
}

/** 一張表格的每一列，各儲存格的文字。 */
function tableRows(label: string): (string | null)[][] {
  const table = within(screen.getByRole("group", { name: label })).getByRole("table");
  return within(table)
    .getAllByRole("row")
    .slice(1)
    .map((row) =>
      within(row)
        .getAllByRole("cell")
        .map((cell) => cell.textContent),
    );
}

/** 「名稱：值」清單裡某一項的值。 */
function valueOf(label: string): string | null {
  return screen.getByText(label).nextElementSibling?.textContent ?? null;
}

function manyFeatures(count: number): FeatureImportance[] {
  return Array.from({ length: count }, (_, index) => ({
    feature: `feature_${index + 1}`,
    mean_abs: (count - index) / 100,
    share: 1 / count,
    mean: 0,
    direction: null,
    missing_share: 0,
  }));
}

describe("ModelExplanationPanel", () => {
  test("shows every note the backend attached to the explanation, as written", () => {
    render(<ModelExplanationPanel model={CLASSIFICATION_DETAIL} />);

    const notes = within(screen.getByRole("list", { name: "模型解釋的說明" }))
      .getAllByRole("listitem")
      .map((item) => item.textContent);
    expect(notes).toEqual(CLASSIFICATION_DETAIL.explanation.notes);
    expect(notes[0]).toBe(NON_CAUSAL_NOTE);
  });

  test("describes what the model relies on and never claims a feature causes price moves or results", () => {
    const { container } = render(<ModelExplanationPanel model={CLASSIFICATION_DETAIL} />);

    expect(screen.getByText(/這裡列的是模型的輸出依據哪些特徵/)).toBeTruthy();
    const ownText = (container.textContent ?? "").replace(NON_CAUSAL_NOTE, "");
    expect(ownText).not.toMatch(/價格變動的原因|導致|勝率/);
  });

  test("says how the contributions were computed, in which unit, and on how many test samples", () => {
    render(<ModelExplanationPanel model={CLASSIFICATION_DETAIL} />);

    expect(valueOf("方法")).toBe("Tree SHAP");
    expect(valueOf("解釋的輸出")).toBe("停利 TP 的分數");
    expect(valueOf("貢獻的單位")).toBe("機率");
    expect(valueOf("解釋的樣本（測試集）")).toBe("172 / 172 筆");
  });

  test("lists the overall contribution of each feature in the order the backend returned", () => {
    render(<ModelExplanationPanel model={CLASSIFICATION_DETAIL} />);

    expect(tableRows("整體的特徵貢獻")).toEqual([
      ["equal_levels_ahead", "0.1381", "5.2%", "-0.0222", "+0.6872", "0.0%"],
      ["fvg_size_atr", "0.1253", "4.7%", "+0.0066", "—", "25.0%"],
    ]);
  });

  test("shows the first definition to begin with, and how few samples it has", () => {
    render(<ModelExplanationPanel model={CLASSIFICATION_DETAIL} />);

    expect((screen.getByRole("radio", { name: "ote_entry_1h" }) as HTMLInputElement).checked).toBe(true);
    expect(screen.getByText(/在被解釋的樣本裡有/).textContent).toBe(
      "ote_entry_1h 在被解釋的樣本裡有 13 筆；樣本少的定義，這裡的數字不確定性很大。",
    );
    expect(tableRows("ote_entry_1h 的特徵貢獻")).toEqual([
      ["log_ret_1", "0.1189", "4.4%", "-0.0841", "—", "0.0%"],
    ]);
  });

  test("shows the contributions of another definition when it is picked", async () => {
    const user = userEvent.setup();
    render(<ModelExplanationPanel model={CLASSIFICATION_DETAIL} />);

    await user.click(screen.getByRole("radio", { name: "silver_bullet_5m" }));

    expect(screen.getByText(/在被解釋的樣本裡有/).textContent).toContain("silver_bullet_5m 在被解釋的樣本裡有 107 筆");
    expect(tableRows("silver_bullet_5m 的特徵貢獻")).toEqual([
      ["equal_levels_ahead", "0.1674", "6.5%", "+0.0081", "+0.8818", "0.0%"],
    ]);
    expect(screen.queryByRole("group", { name: "ote_entry_1h 的特徵貢獻" })).toBeNull();
  });

  test("lists what the classifier relied on in the samples that were actually stopped out, as the model's basis", () => {
    render(<ModelExplanationPanel model={CLASSIFICATION_DETAIL} />);

    expect(screen.getByRole("heading", { name: "偏向停損 SL" })).toBeTruthy();
    expect(
      screen.getByText(
        "模型在實際停損 SL的 117 筆樣本上，平均把這個類別的分數往上推最多的特徵。這是模型的依據，不是虧損的原因。",
      ),
    ).toBeTruthy();
    expect(tableRows("偏向停損 SL")).toEqual([["equal_levels_behind", "+0.0728"]]);
  });

  test("lists what the Expected R model relied on in the samples that actually lost", () => {
    render(<ModelExplanationPanel model={REGRESSION_DETAIL} />);

    expect(valueOf("解釋的輸出")).toBe("淨 R realized_r_net");
    expect(valueOf("貢獻的單位")).toBe("目標本身的單位");
    expect(screen.getByRole("heading", { name: "偏向虧損" })).toBeTruthy();
    expect(
      screen.getByText(
        "模型在實際虧損的 119 筆樣本上，平均把預測（淨 R realized_r_net）往下拉最多的特徵。這是模型的依據，不是虧損的原因。",
      ),
    ).toBeTruthy();
    expect(tableRows("偏向虧損")).toEqual([["equal_levels_behind", "-0.0278"]]);
  });

  test("shows the ten most important features first and the rest on request", async () => {
    const user = userEvent.setup();
    render(<ModelExplanationPanel model={withExplanation({ features: manyFeatures(12) })} />);
    expect(tableRows("整體的特徵貢獻")).toHaveLength(10);

    await user.click(screen.getByRole("button", { name: "顯示全部 12 個特徵" }));

    expect(tableRows("整體的特徵貢獻")).toHaveLength(12);
    await user.click(screen.getByRole("button", { name: "只顯示前 10 個特徵" }));
    expect(tableRows("整體的特徵貢獻")).toHaveLength(10);
  });

  test("says the model has no explanation and why, and shows no numbers, when explaining failed", () => {
    render(
      <ModelExplanationPanel
        model={{
          ...CLASSIFICATION_DETAIL,
          explanation: {
            ...CLASSIFICATION_DETAIL.explanation,
            available: false,
            reason: "ExplanationError: SHAP 的輸出有 2 個類別，模型有 3 個",
            notes: null,
            features: null,
            by_definition: null,
            loss: null,
          },
        }}
      />,
    );

    expect(screen.getByText("這個模型沒有模型解釋。")).toBeTruthy();
    expect(screen.getByText("原因：ExplanationError: SHAP 的輸出有 2 個類別，模型有 3 個")).toBeTruthy();
    expect(screen.queryByRole("table")).toBeNull();
    expect(screen.queryByText("方法")).toBeNull();
  });

  test("says the backend recorded no reason when a failed explanation has none", () => {
    render(<ModelExplanationPanel model={withExplanation({ available: false, reason: null })} />);

    expect(screen.getByText("後端沒有記錄原因。")).toBeTruthy();
  });

  test("says there is no data for each part the explanation is missing, without any numbers", () => {
    render(
      <ModelExplanationPanel
        model={withExplanation({
          method: null,
          unit: null,
          explained_output: null,
          row_count: null,
          total_rows: null,
          notes: null,
          features: null,
          by_definition: null,
          loss: null,
        })}
      />,
    );

    expect(screen.getByText("模型解釋沒有附上說明（沒有資料）。")).toBeTruthy();
    expect(screen.getByText("模型解釋沒有整體的特徵貢獻（沒有資料）。")).toBeTruthy();
    expect(screen.getByText("模型解釋沒有依 Setup 定義分開的結果（沒有資料）。")).toBeTruthy();
    expect(screen.getByText("模型解釋沒有這一段（沒有資料）。")).toBeTruthy();
    expect(valueOf("方法")).toBe("—");
    expect(valueOf("解釋的輸出")).toBe("—");
    expect(valueOf("貢獻的單位")).toBe("—");
    expect(valueOf("解釋的樣本（測試集）")).toBe("— / — 筆");
    expect(screen.queryByRole("table")).toBeNull();
  });

  test("says there is no data when a definition or the loss side has no features", () => {
    render(
      <ModelExplanationPanel
        model={withExplanation({
          notes: [],
          by_definition: { ote_entry_1h: { row_count: 13, features: null } },
          loss: { class: null, target: null, row_count: null, features: null },
        })}
      />,
    );

    expect(screen.queryByRole("list", { name: "模型解釋的說明" })).toBeNull();
    expect(screen.getByText("這個定義沒有特徵的貢獻（沒有資料）。")).toBeTruthy();
    expect(screen.getByText("這一段沒有特徵的貢獻（沒有資料）。")).toBeTruthy();
    expect(screen.getByText(/平均把預測（目標）往下拉最多的特徵/)).toBeTruthy();
  });

  test("draws no bar when no feature has a contribution to compare against", () => {
    const { container } = render(
      <ModelExplanationPanel
        model={withExplanation({
          features: [
            { feature: "atr_pct", mean_abs: null, share: null, mean: null, direction: null, missing_share: null },
          ],
        })}
      />,
    );

    expect(tableRows("整體的特徵貢獻")[0]).toEqual(["atr_pct", "—", "—", "—", "—", "—"]);
    const overall = container.querySelector('[aria-label="整體的特徵貢獻"]');
    expect(overall?.querySelectorAll("rect.fill-secondary")).toHaveLength(0);
  });

  test("draws the longest bar for the largest contribution and shorter ones in proportion", () => {
    const { container } = render(<ModelExplanationPanel model={CLASSIFICATION_DETAIL} />);

    const bars = Array.from(
      container.querySelectorAll('[aria-label="整體的特徵貢獻"] rect.fill-secondary'),
    ).map((bar) => Number(bar.getAttribute("width")));
    expect(bars[0]).toBe(96);
    expect(bars[1]).toBeCloseTo((96 * 0.1252696068678658) / 0.13805628526493957, 6);
  });
});
