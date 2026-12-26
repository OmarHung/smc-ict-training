// @vitest-environment happy-dom
import { render, screen, within } from "@testing-library/react";
import { describe, expect, test } from "vitest";

import { DataTable, type DataTableColumn } from "./DataTable";

interface Fruit {
  name: string;
  count: number;
  note: string | null;
}

const COLUMNS: readonly DataTableColumn<Fruit>[] = [
  { id: "name", header: "名稱", render: (fruit) => fruit.name },
  { id: "count", header: "數量", align: "right", render: (fruit) => fruit.count },
];

const FRUITS: Fruit[] = [
  { name: "apple", count: 3, note: null },
  { name: "pear", count: 0, note: "缺貨" },
];

function renderTable(rows: readonly Fruit[] | null, withDetail = false) {
  return render(
    <DataTable
      columns={COLUMNS}
      emptyMessage="沒有水果。"
      getRowKey={(fruit) => fruit.name}
      label="水果"
      minWidthClass="min-w-160"
      renderDetail={withDetail ? (fruit) => fruit.note : undefined}
      rows={rows}
      skeletonRowCount={4}
    />,
  );
}

describe("DataTable", () => {
  test("renders one row per item under the column headers", () => {
    renderTable(FRUITS);

    const headers = screen.getAllByRole("columnheader").map((header) => header.textContent);
    const cells = screen.getAllByRole("cell").map((cell) => cell.textContent);
    expect(headers).toEqual(["名稱", "數量"]);
    expect(cells).toEqual(["apple", "3", "pear", "0"]);
  });

  test("right-aligns the columns that ask for it", () => {
    renderTable(FRUITS);

    const [nameHeader, countHeader] = screen.getAllByRole("columnheader");
    expect(nameHeader.className).toContain("text-left");
    expect(countHeader.className).toContain("text-right");
  });

  test("keeps a pinned column in view while the table scrolls sideways", () => {
    render(
      <DataTable
        columns={[...COLUMNS, { id: "open", header: "操作", isPinned: true, render: () => "開啟" }]}
        emptyMessage="沒有水果。"
        getRowKey={(fruit) => fruit.name}
        label="水果"
        minWidthClass="min-w-160"
        rows={FRUITS}
        skeletonRowCount={4}
      />,
    );

    const pinnedHeader = screen.getByRole("columnheader", { name: "操作" });
    const pinnedCells = screen.getAllByRole("cell", { name: "開啟" });
    for (const cell of [pinnedHeader, ...pinnedCells]) {
      // 固定在右邊，並且有底色蓋住捲到它下面的欄位
      expect(cell.className).toContain("sticky right-0 bg-surface");
    }
    expect(screen.getByRole("columnheader", { name: "名稱" }).className).not.toContain("sticky");
    expect(screen.getAllByRole("cell", { name: "apple" })[0].className).not.toContain("sticky");
  });

  test("pins the same column in the loading rows so the layout does not jump when data arrives", () => {
    const { container } = render(
      <DataTable
        columns={[...COLUMNS, { id: "open", header: "操作", isPinned: true, render: () => "開啟" }]}
        emptyMessage="沒有水果。"
        getRowKey={(fruit) => fruit.name}
        label="水果"
        minWidthClass="min-w-160"
        rows={null}
        skeletonRowCount={2}
      />,
    );

    const rows = [...container.querySelectorAll("tbody tr")];
    expect(rows).toHaveLength(2);
    for (const row of rows) {
      const cells = [...row.querySelectorAll("td")];
      expect(cells.at(-1)?.className).toContain("sticky right-0 bg-surface");
      expect(cells[0].className).not.toContain("sticky");
    }
  });

  test("names the scrollable area and lets the keyboard reach it", () => {
    renderTable(FRUITS);

    const area = screen.getByRole("group", { name: "水果" });
    expect(area.getAttribute("tabindex")).toBe("0");
    expect(within(area).getByRole("table").className).toContain("min-w-160");
  });

  test("shows placeholder rows and no values while loading", () => {
    renderTable(null);

    expect(screen.getAllByRole("columnheader")).toHaveLength(2);
    expect(screen.queryAllByRole("cell")).toHaveLength(0);
    expect(document.querySelectorAll('tr[aria-hidden="true"]')).toHaveLength(4);
  });

  test("explains an empty list instead of drawing an empty table", () => {
    renderTable([]);

    expect(screen.getByText("沒有水果。")).toBeTruthy();
    expect(screen.queryByRole("table")).toBeNull();
  });

  test("adds a full-width row beneath the items that have extra detail", () => {
    renderTable(FRUITS, true);

    const detail = screen.getByText("缺貨");
    expect(detail.closest("td")?.getAttribute("colspan")).toBe("2");
    expect(screen.getAllByRole("row")).toHaveLength(4);
  });
});
