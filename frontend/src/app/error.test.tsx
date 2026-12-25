// @vitest-environment happy-dom
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test, vi } from "vitest";

import ErrorPage from "./error";

describe("ErrorPage", () => {
  test("tells the user what went wrong", () => {
    render(<ErrorPage error={new Error("渲染失敗")} retry={vi.fn()} />);

    const alert = screen.getByRole("alert");
    expect(alert.textContent).toContain("頁面發生錯誤");
    expect(alert.textContent).toContain("渲染失敗");
  });

  test("retries the page when the button is pressed", async () => {
    const user = userEvent.setup();
    const retry = vi.fn();
    render(<ErrorPage error={new Error("渲染失敗")} retry={retry} />);

    await user.click(screen.getByRole("button", { name: "重新載入這個頁面" }));

    expect(retry).toHaveBeenCalledOnce();
  });
});
