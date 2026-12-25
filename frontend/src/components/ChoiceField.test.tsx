// @vitest-environment happy-dom
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test, vi } from "vitest";

import { ChoiceField } from "./ChoiceField";

const OPTIONS = [
  { value: "1H", label: "1H" },
  { value: "4H", label: "4H" },
] as const;

type Option = (typeof OPTIONS)[number]["value"];

type FieldOverrides = {
  type?: "checkbox" | "radio";
  selected?: readonly Option[];
  disabled?: boolean;
  hint?: string;
  error?: string;
};

function renderField(overrides: FieldOverrides = {}, onChange = vi.fn()) {
  const { type = "checkbox", selected = [], disabled, hint, error } = overrides;

  return render(
    <ChoiceField
      disabled={disabled}
      error={error}
      hint={hint}
      legend="時間框架"
      name="timeframes"
      onChange={onChange}
      options={OPTIONS}
      selected={selected}
      type={type}
    />,
  );
}

describe("ChoiceField", () => {
  test("groups the options under the legend", () => {
    renderField();

    expect(screen.getByRole("group", { name: "時間框架" })).toBeTruthy();
    expect(screen.getAllByRole("checkbox")).toHaveLength(2);
  });

  test("checks the selected options only", () => {
    renderField({ selected: ["4H"] });

    expect(screen.getByRole<HTMLInputElement>("checkbox", { name: "1H" }).checked).toBe(false);
    expect(screen.getByRole<HTMLInputElement>("checkbox", { name: "4H" }).checked).toBe(true);
  });

  test("reports the value of the option that was clicked", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    renderField({}, onChange);

    await user.click(screen.getByRole("checkbox", { name: "4H" }));

    expect(onChange).toHaveBeenCalledExactlyOnceWith("4H");
  });

  test("renders radios that share a name when only one may be chosen", () => {
    renderField({ type: "radio", selected: ["1H"] });

    const radios = screen.getAllByRole<HTMLInputElement>("radio");
    expect(radios.map((radio) => radio.name)).toEqual(["timeframes", "timeframes"]);
    expect(radios.map((radio) => radio.checked)).toEqual([true, false]);
  });

  test("ignores clicks while disabled", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    renderField({ disabled: true }, onChange);

    await user.click(screen.getByRole("checkbox", { name: "1H" }));

    expect(screen.getByRole<HTMLInputElement>("checkbox", { name: "1H" }).disabled).toBe(true);
    expect(onChange).not.toHaveBeenCalled();
  });

  test("shows the hint and announces the error", () => {
    renderField({ hint: "只有 K 線需要時間框架。", error: "請至少選擇一個時間框架。" });

    expect(screen.getByText("只有 K 線需要時間框架。")).toBeTruthy();
    expect(screen.getByRole("alert").textContent).toBe("請至少選擇一個時間框架。");
  });

  test("shows neither a hint nor an error when there is none", () => {
    renderField();

    expect(screen.queryByRole("alert")).toBeNull();
  });
});
