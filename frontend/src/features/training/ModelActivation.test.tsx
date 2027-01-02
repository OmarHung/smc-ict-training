// @vitest-environment happy-dom
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test, vi } from "vitest";

import { renderWithProviders } from "@/test/renderWithProviders";
import {
  BACKEND_UNREACHABLE_RESPONSE,
  countRequests,
  stubBackend,
  successResponse,
  type StubResponse,
} from "@/test/stubBackend";
import {
  ACTIVATED_DETAIL,
  ACTIVE_DETAIL,
  activatePath,
  CLASSIFICATION_DETAIL,
  CLASSIFICATION_MODEL_ID,
  deactivatePath,
  GATES_FAILED_RESPONSE,
  NOT_ACTIVE_RESPONSE,
} from "@/test/trainingFixtures";
import type { ModelDetail } from "@/types/training";

import { ModelActivation } from "./ModelActivation";

const ACTIVATE = activatePath(CLASSIFICATION_MODEL_ID);
const DEACTIVATE = deactivatePath(ACTIVE_DETAIL.id);

function renderActivation(model: ModelDetail, routes: Record<string, StubResponse> = {}) {
  const fetchMock = stubBackend(routes);
  renderWithProviders(<ModelActivation model={model} />);
  return fetchMock;
}

function checkRows(label: string): (string | null)[] {
  return within(screen.getByRole("list", { name: label }))
    .getAllByRole("listitem")
    .map((item) => item.textContent);
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("ModelActivation", () => {
  test("says the model is not in use and shows every activation check with its result and reason", () => {
    renderActivation(CLASSIFICATION_DETAIL);

    expect(screen.getByText("未使用")).toBeTruthy();
    expect(checkRows("啟用檢查")).toEqual([
      "未通過測試集樣本數測試集有 172 筆有成交的樣本（至少要 200 筆）",
      `未通過比基準好${CLASSIFICATION_DETAIL.summary}`,
      "通過機率經過校準機率經過 sigmoid 校準",
      "未通過校準誤差 ECE測試集校準後的 ECE 是 0.1088（上限 0.1）",
      "通過執行環境的套件版本執行環境的 Python 與套件版本和訓練時相同",
    ]);
    expect(screen.getByText("登錄當下：未通過")).toBeTruthy();
  });

  test("marks the model in use and says when and by whom it was activated", () => {
    renderActivation(ACTIVE_DETAIL);

    expect(screen.getByText("使用中")).toBeTruthy();
    expect(screen.getByText("啟用於 2026-12-26 02:00:00 UTC · admin")).toBeTruthy();
    expect(screen.getByText("登錄當下：通過")).toBeTruthy();
    expect(screen.getByRole("button", { name: "停用這個模型" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "啟用這個模型" })).toBeNull();
  });

  test("says when the model was last deactivated", () => {
    renderActivation({ ...CLASSIFICATION_DETAIL, deactivated_at: "2026-12-26T04:00:00Z" });

    expect(screen.getByText("上次停用於 2026-12-26 04:00:00 UTC")).toBeTruthy();
  });

  test("says so when the backend reports no checks at all", () => {
    renderActivation({ ...CLASSIFICATION_DETAIL, activation: { passed: true, checks: [] } });

    expect(screen.getByText("後端沒有回報任何檢查項目。")).toBeTruthy();
  });

  test("asks for confirmation first and sends nothing until it is confirmed", async () => {
    const user = userEvent.setup();
    const fetchMock = renderActivation(CLASSIFICATION_DETAIL, {
      [ACTIVATE]: successResponse(ACTIVATED_DETAIL),
    });

    await user.click(screen.getByRole("button", { name: "啟用這個模型" }));

    const confirmation = within(screen.getByRole("group", { name: "確認" }));
    expect(
      confirmation.getByText(
        "確定要啟用 setup-outcome-rf v1 嗎？同一種模型（分類 Classification）如果已經有使用中的，要先通過比較才能替換。",
      ),
    ).toBeTruthy();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  test("moves the keyboard focus to the confirmation, and back to the button when it is cancelled", async () => {
    const user = userEvent.setup();
    renderActivation(CLASSIFICATION_DETAIL);

    await user.click(screen.getByRole("button", { name: "啟用這個模型" }));

    // 焦點在確認區塊本身，不在「確定」按鈕上：連按兩次 Enter 不會直接送出
    expect(document.activeElement).toBe(screen.getByRole("group", { name: "確認" }));
    await user.click(screen.getByRole("button", { name: "取消" }));

    expect(document.activeElement).toBe(screen.getByRole("button", { name: "啟用這個模型" }));
  });

  test("sends nothing and goes back to the button when the confirmation is cancelled", async () => {
    const user = userEvent.setup();
    const fetchMock = renderActivation(CLASSIFICATION_DETAIL, {
      [ACTIVATE]: successResponse(ACTIVATED_DETAIL),
    });
    await user.click(screen.getByRole("button", { name: "啟用這個模型" }));

    await user.click(screen.getByRole("button", { name: "取消" }));

    expect(screen.queryByRole("group", { name: "確認" })).toBeNull();
    expect(screen.getByRole("button", { name: "啟用這個模型" })).toBeTruthy();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  test("activates the model once it is confirmed and says it was activated", async () => {
    const user = userEvent.setup();
    const fetchMock = renderActivation(CLASSIFICATION_DETAIL, {
      [ACTIVATE]: successResponse(ACTIVATED_DETAIL),
    });
    await user.click(screen.getByRole("button", { name: "啟用這個模型" }));

    await user.click(screen.getByRole("button", { name: "確定啟用" }));

    expect((await screen.findByRole("status")).textContent).toBe(
      "已啟用 setup-outcome-rf v1。模型清單與明細會重新向後端取得。",
    );
    expect(countRequests(fetchMock, ACTIVATE)).toBe(1);
    expect(fetchMock.mock.calls[0][1]?.method).toBe("POST");
  });

  test("lists each failed check with its reason, and none of the passed ones, when activation is refused", async () => {
    const user = userEvent.setup();
    renderActivation(CLASSIFICATION_DETAIL, { [ACTIVATE]: GATES_FAILED_RESPONSE });
    await user.click(screen.getByRole("button", { name: "啟用這個模型" }));

    await user.click(screen.getByRole("button", { name: "確定啟用" }));

    const alert = within(await screen.findByRole("alert"));
    expect(alert.getByText("啟用沒有成功")).toBeTruthy();
    expect(alert.getByText("模型 setup-outcome-rf v1 有 3 項啟用的檢查沒有通過，不能啟用")).toBeTruthy();
    expect(alert.getByText("MODEL_GATES_FAILED · HTTP 409")).toBeTruthy();
    expect(checkRows("沒有通過的檢查")).toEqual([
      "未通過測試集樣本數測試集有 172 筆有成交的樣本（至少要 200 筆）",
      `未通過比基準好${CLASSIFICATION_DETAIL.summary}`,
      "未通過校準誤差 ECE測試集校準後的 ECE 是 0.1088（上限 0.1）",
    ]);
    expect(screen.queryByRole("status")).toBeNull();
  });

  test("shows the backend error without a list of checks when the failure is not about the checks", async () => {
    const user = userEvent.setup();
    renderActivation(CLASSIFICATION_DETAIL, { [ACTIVATE]: BACKEND_UNREACHABLE_RESPONSE });
    await user.click(screen.getByRole("button", { name: "啟用這個模型" }));

    await user.click(screen.getByRole("button", { name: "確定啟用" }));

    expect(within(await screen.findByRole("alert")).getByText("啟用沒有成功")).toBeTruthy();
    expect(screen.queryByRole("list", { name: "沒有通過的檢查" })).toBeNull();
  });

  test("deactivates the model in use after a confirmation that says no model will be left in use", async () => {
    const user = userEvent.setup();
    const fetchMock = renderActivation(ACTIVE_DETAIL, {
      [DEACTIVATE]: successResponse({ ...ACTIVE_DETAIL, is_active: false }),
    });

    await user.click(screen.getByRole("button", { name: "停用這個模型" }));
    expect(
      screen.getByText(
        "確定要停用 setup-outcome-lr v3 嗎？停用之後，這一種模型（分類 Classification）就沒有使用中的模型。",
      ),
    ).toBeTruthy();
    expect(fetchMock).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: "確定停用" }));

    expect((await screen.findByRole("status")).textContent).toContain("已停用 setup-outcome-lr v3");
    expect(countRequests(fetchMock, DEACTIVATE)).toBe(1);
  });

  test("shows the backend error when deactivation is refused", async () => {
    const user = userEvent.setup();
    renderActivation(ACTIVE_DETAIL, { [DEACTIVATE]: NOT_ACTIVE_RESPONSE });
    await user.click(screen.getByRole("button", { name: "停用這個模型" }));

    await user.click(screen.getByRole("button", { name: "確定停用" }));

    const alert = within(await screen.findByRole("alert"));
    expect(alert.getByText("停用沒有成功")).toBeTruthy();
    expect(alert.getByText("模型 setup-outcome-rf v1 目前不是使用中")).toBeTruthy();
  });

  test("clears the previous refusal when the action is requested again", async () => {
    const user = userEvent.setup();
    renderActivation(CLASSIFICATION_DETAIL, { [ACTIVATE]: GATES_FAILED_RESPONSE });
    await user.click(screen.getByRole("button", { name: "啟用這個模型" }));
    await user.click(screen.getByRole("button", { name: "確定啟用" }));
    await screen.findByRole("alert");

    await user.click(screen.getByRole("button", { name: "啟用這個模型" }));

    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.queryByRole("list", { name: "沒有通過的檢查" })).toBeNull();
  });
});
