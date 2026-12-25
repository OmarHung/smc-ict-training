// @vitest-environment happy-dom
import { render, screen } from "@testing-library/react";
import { describe, expect, test } from "vitest";

import { StatusBadge } from "./StatusBadge";

describe("StatusBadge", () => {
  test("shows the status as text, not only as a colour", () => {
    render(<StatusBadge label="異常" tone="negative" />);

    expect(screen.getByText("異常")).toBeTruthy();
  });

  test.each([
    ["positive", "text-positive-ink"],
    ["warning", "text-warning"],
    ["negative", "text-negative"],
    ["neutral", "text-secondary"],
    ["muted", "text-muted"],
  ] as const)("uses the %s tone classes", (tone, expectedClass) => {
    render(<StatusBadge label="狀態" tone={tone} />);

    expect(screen.getByText("狀態").className).toContain(expectedClass);
  });
});
