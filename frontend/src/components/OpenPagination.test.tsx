// @vitest-environment happy-dom
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, test, vi } from "vitest";

import { OpenPagination, withLookahead } from "./OpenPagination";

function renderPagination(offset: number, fetchedCount: number) {
  const onChange = vi.fn();
  const { container } = render(
    <OpenPagination
      fetchedCount={fetchedCount}
      isUpdating={false}
      offset={offset}
      onChange={onChange}
      pageSize={20}
    />,
  );
  return { onChange, container };
}
const button = (name: string) => screen.getByRole<HTMLButtonElement>("button", { name });

describe("OpenPagination", () => {
  test("asks for one more than a page and hides when there is only one page", () => {
    expect(withLookahead(20)).toBe(21);
    expect(renderPagination(0, 20).container.childElementCount).toBe(0);
  });

  test("does not count the extra record as shown", () => {
    const { onChange } = renderPagination(0, 21);

    expect(screen.getByText("第 1–20 筆")).toBeTruthy();
    expect(button("上一頁").disabled).toBe(true);
    fireEvent.click(button("下一頁"));
    expect(onChange).toHaveBeenCalledWith(20);
  });

  test("can go back from an empty last page", () => {
    const { onChange } = renderPagination(20, 0);

    expect(screen.getByText("這一頁沒有資料")).toBeTruthy();
    expect(button("下一頁").disabled).toBe(true);
    fireEvent.click(button("上一頁"));
    expect(onChange).toHaveBeenCalledWith(0);
  });
});
