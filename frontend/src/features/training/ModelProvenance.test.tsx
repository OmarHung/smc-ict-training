// @vitest-environment happy-dom
import { render, screen, within } from "@testing-library/react";
import { describe, expect, test } from "vitest";

import { CLASSIFICATION_DETAIL, REGRESSION_DETAIL, TEST_REUSE_NOTE } from "@/test/trainingFixtures";

import { ModelProvenance } from "./ModelProvenance";

/** 「名稱：值」清單裡某一項的值。 */
function valueOf(label: string): string | null {
  return screen.getByText(label).nextElementSibling?.textContent ?? null;
}

describe("ModelProvenance", () => {
  test("shows which dataset version, checksum and feature version the model was trained on", () => {
    render(<ModelProvenance model={CLASSIFICATION_DETAIL} />);

    expect(valueOf("模型編號")).toBe(CLASSIFICATION_DETAIL.id);
    expect(valueOf("種類與演算法")).toBe("分類 Classification · Random Forest");
    expect(valueOf("資料集與版本")).toBe("btc-eth-2026 v2");
    expect(valueOf("資料集版本編號")).toBe(CLASSIFICATION_DETAIL.dataset.id);
    expect(valueOf("資料集內容雜湊 dataset_checksum")).toBe(CLASSIFICATION_DETAIL.dataset_checksum);
    expect(valueOf("資料集的模組版本 dataset_versions")).toBe(
      "rule 1.0.0 · label 1.0.0 · setup 1.0.0 · dataset 1.0.0 · feature 1.0.0",
    );
    expect(valueOf("特徵版本 feature_version")).toBe("1.0.0");
    expect(valueOf("特徵數")).toBe("3");
  });

  test("shows the settings fingerprint, the training job and who created the model when", () => {
    render(<ModelProvenance model={CLASSIFICATION_DETAIL} />);

    expect(valueOf("訓練版本 training_version")).toBe("1.0.0");
    expect(valueOf("設定指紋 spec_fingerprint")).toBe("f7397249a8fd8a17");
    expect(valueOf("訓練工作")).toBe(CLASSIFICATION_DETAIL.training_job_id);
    expect(valueOf("建立")).toBe("2026-12-26 00:52:58 UTC · admin");
  });

  test("shows the artifact checksum and size, the library versions and the MLflow run", () => {
    render(<ModelProvenance model={CLASSIFICATION_DETAIL} />);

    expect(valueOf("模型檔檢查碼 artifact_checksum")).toBe(CLASSIFICATION_DETAIL.artifact_checksum);
    expect(valueOf("模型檔大小 artifact_size")).toBe("263.4 KB（269,735 bytes）");
    expect(valueOf("套件版本 library_versions")).toBe(
      "python 3.12.16 · scikit-learn 1.10.0 · shap 0.54.1",
    );
    expect(valueOf("MLflow run")).toBe("51230967acda45669a756c4e63c5f333");
  });

  test("says the run was not recorded in MLflow and why, instead of showing a run id", () => {
    render(<ModelProvenance model={REGRESSION_DETAIL} />);

    expect(valueOf("MLflow run")).toBe(
      "沒有記錄到 MLflow：無法連線到追蹤伺服器 http://mlflow:5000",
    );
  });

  test("says only that the run was not recorded when the backend gives no reason", () => {
    render(<ModelProvenance model={{ ...REGRESSION_DETAIL, tracking_error: null }} />);

    expect(valueOf("MLflow run")).toBe("沒有記錄到 MLflow");
  });

  test("warns how many models of the same kind were evaluated on the same test set, in the backend's words", () => {
    render(<ModelProvenance model={CLASSIFICATION_DETAIL} />);

    expect(screen.getByText(/^這個資料集版本的測試集/).textContent).toBe(
      "這個資料集版本的測試集，已經用來評估過 4 個同類的模型。",
    );
    expect(screen.getByText(TEST_REUSE_NOTE)).toBeTruthy();
  });

  test("shows only the count when the backend adds no reminder about reusing the test set", () => {
    render(<ModelProvenance model={REGRESSION_DETAIL} />);

    expect(screen.getByText(/^這個資料集版本的測試集/).textContent).toContain("2 個同類的模型");
    expect(screen.queryByText(TEST_REUSE_NOTE)).toBeNull();
  });

  test("lists every feature the model uses", () => {
    render(<ModelProvenance model={CLASSIFICATION_DETAIL} />);

    const features = within(screen.getByRole("list", { name: "使用的特徵" }))
      .getAllByRole("listitem")
      .map((item) => item.textContent);
    expect(features).toEqual(["atr_pct", "equal_levels_ahead", "fvg_size_atr"]);
    expect(screen.getByText("使用的特徵（3 個）")).toBeTruthy();
  });

  test("shows the complete settings the model was trained with", () => {
    render(<ModelProvenance model={CLASSIFICATION_DETAIL} />);

    const spec = JSON.parse(screen.getByLabelText("這個模型使用的完整設定").textContent ?? "");
    expect(spec).toEqual(CLASSIFICATION_DETAIL.spec);
  });

  test("shows a dash when the model has no library or module versions recorded", () => {
    render(
      <ModelProvenance
        model={{ ...CLASSIFICATION_DETAIL, library_versions: {}, dataset_versions: {} }}
      />,
    );

    expect(valueOf("套件版本 library_versions")).toBe("—");
    expect(valueOf("資料集的模組版本 dataset_versions")).toBe("—");
  });
});
