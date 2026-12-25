// @vitest-environment happy-dom
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test, vi } from "vitest";

import { limitRows, RowLimitToggle } from "./RowLimitToggle";

describe("limitRows", () => {
  test("keeps only the first rows until everything is asked for", () => {
    expect(limitRows([1, 2, 3], 2, false)).toEqual([1, 2]);
    expect(limitRows([1, 2, 3], 2, true)).toEqual([1, 2, 3]);
  });

  test("returns a short list as it is", () => {
    expect(limitRows([1], 2, false)).toEqual([1]);
  });
});

describe("RowLimitToggle", () => {
  test("is not shown when every row already fits", () => {
    render(<RowLimitToggle isShowingAll={false} limit={8} onToggle={vi.fn()} total={8} />);

    expect(screen.queryByRole("button")).toBeNull();
  });

  test("offers to show everything, with the real total", async () => {
    const user = userEvent.setup();
    const onToggle = vi.fn();
    render(<RowLimitToggle isShowingAll={false} limit={8} onToggle={onToggle} total={1234} />);

    await user.click(screen.getByRole("button", { name: "顯示全部 1,234 筆" }));

    expect(onToggle).toHaveBeenCalledOnce();
  });

  test("offers to collapse again once everything is shown", () => {
    render(<RowLimitToggle isShowingAll limit={8} onToggle={vi.fn()} total={20} />);

    expect(screen.getByRole("button", { name: "只顯示最近 8 筆" })).toBeTruthy();
  });
});
