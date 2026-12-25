// @vitest-environment happy-dom
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test, vi } from "vitest";

import { ApiError } from "@/services/apiError";
import { BACKEND_UNREACHABLE, LAST_SUCCESS_AT } from "@/test/fixtures";

import { ErrorState } from "./ErrorState";

describe("ErrorState", () => {
  test("explains what failed with the message, code and http status", () => {
    render(
      <ErrorState
        error={BACKEND_UNREACHABLE}
        lastSuccessAt={null}
        onRetry={vi.fn()}
        title="無法取得系統狀態"
      />,
    );

    expect(screen.getByText("無法取得系統狀態")).toBeTruthy();
    expect(screen.getByText(BACKEND_UNREACHABLE.message)).toBeTruthy();
    expect(screen.getByText("BACKEND_UNREACHABLE · HTTP 502")).toBeTruthy();
    expect(screen.queryByText(/上次成功取得/)).toBeNull();
  });

  test("omits the http status when no response was received", () => {
    const error = new ApiError({ code: "NETWORK_ERROR", message: "無法連線", status: 0 });

    render(<ErrorState error={error} lastSuccessAt={null} onRetry={vi.fn()} title="失敗" />);

    expect(screen.getByText("NETWORK_ERROR")).toBeTruthy();
    expect(screen.queryByText(/HTTP/)).toBeNull();
  });

  test("shows when the data was last good", () => {
    render(
      <ErrorState
        error={BACKEND_UNREACHABLE}
        lastSuccessAt={LAST_SUCCESS_AT}
        onRetry={vi.fn()}
        title="失敗"
      />,
    );

    expect(screen.getByText("2026-12-25 15:29:50 UTC")).toBeTruthy();
  });

  test("calls onRetry when the retry button is pressed", async () => {
    const user = userEvent.setup();
    const onRetry = vi.fn();
    render(
      <ErrorState error={BACKEND_UNREACHABLE} lastSuccessAt={null} onRetry={onRetry} title="失敗" />,
    );

    await user.click(screen.getByRole("button", { name: "重試" }));

    expect(onRetry).toHaveBeenCalledOnce();
  });
});
