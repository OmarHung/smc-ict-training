// @vitest-environment happy-dom
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test, vi } from "vitest";

import { SelectField } from "./SelectField";

const OPTIONS = [
  { value: "train", label: "訓練 Train" },
  { value: "test", label: "測試 Test" },
] as const;

type Option = (typeof OPTIONS)[number]["value"];

type FieldOverrides = {
  value?: Option | "";
  hint?: string;
  error?: string;
};

function renderField({ value = "", hint, error }: FieldOverrides = {}, onChange = vi.fn()) {
  render(
    <SelectField
      emptyLabel="全部"
      error={error}
      hint={hint}
      label="切分"
      onChange={onChange}
      options={OPTIONS}
      value={value}
    />,
  );
  return onChange;
}

describe("SelectField", () => {
  test("offers the empty choice first, followed by the options", () => {
    renderField();

    const labels = screen.getAllByRole("option").map((option) => option.textContent);
    expect(labels).toEqual(["全部", "訓練 Train", "測試 Test"]);
  });

  test("reports the chosen option", async () => {
    const user = userEvent.setup();
    const onChange = renderField();

    await user.selectOptions(screen.getByLabelText("切分"), "test");

    expect(onChange).toHaveBeenCalledWith("test");
  });

  test("reports an empty value when the choice is cleared", async () => {
    const user = userEvent.setup();
    const onChange = renderField({ value: "test" });

    await user.selectOptions(screen.getByLabelText("切分"), "");

    expect(onChange).toHaveBeenCalledWith("");
  });

  test("is not marked invalid and has no description when there is no hint or error", () => {
    renderField();

    const select = screen.getByLabelText("切分");
    expect(select.getAttribute("aria-invalid")).toBe("false");
    expect(select.getAttribute("aria-describedby")).toBeNull();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  test("connects the hint and the error to the select without changing its name", () => {
    renderField({ hint: "只列出建好的版本。", error: "請選擇一個版本。" });

    const select = screen.getByRole("combobox", { name: "切分" });
    expect(select.getAttribute("aria-invalid")).toBe("true");
    expect(screen.getByRole("alert").textContent).toBe("請選擇一個版本。");
    const described = (select.getAttribute("aria-describedby") ?? "")
      .split(" ")
      .map((id) => document.getElementById(id)?.textContent);
    expect(described).toEqual(["只列出建好的版本。", "請選擇一個版本。"]);
  });
});
