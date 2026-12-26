// @vitest-environment happy-dom
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test, vi } from "vitest";

import {
  ExpandButton,
  figureCell,
  figureColumn,
  labelCell,
  timeCell,
} from "./ledgerCells";

describe("cells", () => {
  test("shows a figure and a label as they are given", () => {
    const { container } = render(
      <>
        {figureCell("3,301.2")}
        {labelCell("做多 Long")}
      </>,
    );

    expect(container.textContent).toBe("3,301.2做多 Long");
  });

  test("shows a time to the minute in UTC", () => {
    const { container } = render(<>{timeCell("2026-12-26T03:45:00Z")}</>);

    expect(container.textContent).toBe("2026-12-26 03:45 UTC");
  });

  test("shows a dash when there is no time", () => {
    const { container } = render(<>{timeCell(null)}</>);

    expect(container.textContent).toBe("—");
  });
});

describe("figureColumn", () => {
  test("builds a right-aligned column that shows the formatted value of a row", () => {
    const column = figureColumn<{ price: number }>("price", "價格", (row) => `$${row.price}`);

    const { container } = render(<>{column.render({ price: 12 })}</>);

    expect(column).toMatchObject({ id: "price", header: "價格", align: "right" });
    expect(container.textContent).toBe("$12");
  });
});

describe("ExpandButton", () => {
  test("offers to expand a collapsed row and says which row", async () => {
    const user = userEvent.setup();
    const onToggle = vi.fn();
    render(<ExpandButton controls="detail-1" isExpanded={false} label="訊號 abc" onToggle={onToggle} />);

    const button = screen.getByRole("button", { name: "展開 訊號 abc" });
    await user.click(button);

    expect(button.textContent).toBe("展開");
    expect(button.getAttribute("aria-expanded")).toBe("false");
    expect(button.getAttribute("aria-controls")).toBeNull();
    expect(onToggle).toHaveBeenCalledOnce();
  });

  test("offers to collapse an expanded row and points at its detail", () => {
    render(<ExpandButton controls="detail-1" isExpanded label="訊號 abc" onToggle={vi.fn()} />);

    const button = screen.getByRole("button", { name: "收合 訊號 abc" });

    expect(button.textContent).toBe("收合");
    expect(button.getAttribute("aria-expanded")).toBe("true");
    expect(button.getAttribute("aria-controls")).toBe("detail-1");
  });
});
