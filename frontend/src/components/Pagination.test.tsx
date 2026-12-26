// @vitest-environment happy-dom
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test, vi } from "vitest";

import type { PageMeta } from "@/lib/pagination";

import { Pagination } from "./Pagination";

const PAGE_SIZE = 25;

function renderPagination(meta: PageMeta, isUpdating = false, onChange = vi.fn()) {
  render(
    <Pagination
      isUpdating={isUpdating}
      meta={meta}
      onChange={onChange}
      pageSize={PAGE_SIZE}
      rowCount={Math.min(PAGE_SIZE, meta.total - meta.offset)}
    />,
  );
  return onChange;
}

function button(name: string): HTMLButtonElement {
  return screen.getByRole<HTMLButtonElement>("button", { name });
}

describe("Pagination", () => {
  test("says which rows are shown and how many there are in total", () => {
    renderPagination({ total: 60, limit: PAGE_SIZE, offset: 25 });

    expect(screen.getByText("第 26–50 筆，共 60 筆")).toBeTruthy();
  });

  test("moves one page forward or back", async () => {
    const user = userEvent.setup();
    const onChange = renderPagination({ total: 60, limit: PAGE_SIZE, offset: 25 });

    await user.click(button("下一頁"));
    await user.click(button("上一頁"));

    expect(onChange.mock.calls).toEqual([[50], [0]]);
  });

  test("cannot go back from the first page or forward from the last", () => {
    renderPagination({ total: 20, limit: PAGE_SIZE, offset: 0 });

    expect(button("上一頁").disabled).toBe(true);
    expect(button("下一頁").disabled).toBe(true);
  });

  test("cannot change page while the next page is still on its way", () => {
    renderPagination({ total: 60, limit: PAGE_SIZE, offset: 25 }, true);

    expect(button("上一頁").disabled).toBe(true);
    expect(button("下一頁").disabled).toBe(true);
  });
});
