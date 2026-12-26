// @vitest-environment happy-dom
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, test, vi } from "vitest";

import { ConfirmAction } from "./ConfirmAction";

function renderAction(props: Partial<Parameters<typeof ConfirmAction>[0]> = {}) {
  const onConfirm = vi.fn();
  render(
    <ConfirmAction
      confirmLabel="確定停止"
      error={null}
      isPending={false}
      label="停止"
      onConfirm={onConfirm}
      {...props}
    >
      停止之後不能還原。
    </ConfirmAction>,
  );
  return onConfirm;
}
const press = (name: string) => fireEvent.click(screen.getByRole("button", { name }));

describe("ConfirmAction", () => {
  test("puts the focus on cancel, so a stray Enter sends nothing", () => {
    const onConfirm = renderAction();
    press("停止");

    expect(screen.getByRole("alertdialog", { name: "確認停止" }).textContent).toContain("不能還原");
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "取消" }));
    expect(onConfirm).not.toHaveBeenCalled();
  });

  test("Escape cancels and returns the focus to the button", () => {
    const onConfirm = renderAction();
    press("停止");
    fireEvent.keyDown(screen.getByRole("alertdialog"), { key: "a" });
    fireEvent.keyDown(screen.getByRole("alertdialog"), { key: "Escape" });

    expect(document.activeElement).toBe(screen.getByRole("button", { name: "停止" }));
    expect(onConfirm).not.toHaveBeenCalled();
  });

  test("sends once after the confirmation", () => {
    const onConfirm = renderAction();
    press("停止");
    press("確定停止");

    expect(onConfirm).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("alertdialog")).toBeNull();
  });

  test("does not open while the check says no", () => {
    renderAction({ canOpen: () => false });
    press("停止");

    expect(screen.queryByRole("alertdialog")).toBeNull();
  });

  test("shows that it is sending, and what went wrong", () => {
    renderAction({ isPending: true, error: new Error("壞了") });

    expect(screen.getByRole<HTMLButtonElement>("button", { name: "送出中…" }).disabled).toBe(true);
    expect(screen.getByText("停止的請求失敗")).toBeTruthy();
  });
});
