// @vitest-environment happy-dom
import { afterEach, describe, expect, test } from "vitest";

import { readChartTheme, withAlpha } from "./chartTheme";

const COLOR_VARIABLES = {
  "--chart-background": "#101113",
  "--chart-text": "#8a8f98",
  "--chart-grid": "#1c1e22",
  "--chart-border": "#26292e",
  "--chart-crosshair": "#8a8f98",
  "--chart-label": "#3a3e45",
  "--chart-up": "#2ebd85",
  "--chart-down": "#f6465d",
  "--chart-unclosed": "#f0b90b",
  "--chart-neutral": "#bdbdc0",
  "--chart-session": "#6f8fd8",
  "--chart-killzone": "#a884d9",
  "--chart-macro": "#4fb0c6",
};

function createContainer(variables: Record<string, string>): HTMLElement {
  const container = document.createElement("div");
  for (const [name, value] of Object.entries(variables)) {
    container.style.setProperty(name, ` ${value} `);
  }
  container.style.fontFamily = "monospace";
  container.style.fontSize = "12px";
  document.body.append(container);
  return container;
}

afterEach(() => {
  document.body.replaceChildren();
});

describe("readChartTheme", () => {
  test("reads every colour from the css variables on the container", () => {
    const theme = readChartTheme(createContainer(COLOR_VARIABLES));

    expect(theme.colors).toEqual({
      background: "#101113",
      text: "#8a8f98",
      grid: "#1c1e22",
      border: "#26292e",
      crosshair: "#8a8f98",
      label: "#3a3e45",
      up: "#2ebd85",
      down: "#f6465d",
      unclosed: "#f0b90b",
      neutral: "#bdbdc0",
      session: "#6f8fd8",
      killzone: "#a884d9",
      macro: "#4fb0c6",
    });
  });

  test("reads the font the axis labels should use", () => {
    const theme = readChartTheme(createContainer(COLOR_VARIABLES));

    expect(theme.fontFamily).toBe("monospace");
    expect(theme.fontSize).toBe(12);
  });

  test("refuses to guess a colour when the container has no chart variables", () => {
    const incomplete = Object.fromEntries(
      Object.entries(COLOR_VARIABLES).filter(([name]) => name !== "--chart-unclosed"),
    );

    expect(() => readChartTheme(createContainer(incomplete))).toThrow(/--chart-unclosed/);
  });
});

describe("withAlpha", () => {
  test.each([
    ["#f0b90b", 0.5, "#f0b90b80"],
    ["#F0B90B", 1, "#F0B90Bff"],
    ["#2ebd85", 0, "#2ebd8500"],
    ["#2ebd85", 0.35, "#2ebd8559"],
  ])("adds %s at alpha %d → %s", (color, alpha, expected) => {
    expect(withAlpha(color, alpha)).toBe(expected);
  });

  test("clamps an alpha outside 0 to 1", () => {
    expect(withAlpha("#2ebd85", 2)).toBe("#2ebd85ff");
    expect(withAlpha("#2ebd85", -1)).toBe("#2ebd8500");
  });

  test("returns a colour in another notation unchanged", () => {
    expect(withAlpha("rgb(46 189 133)", 0.5)).toBe("rgb(46 189 133)");
    expect(withAlpha("#abc", 0.5)).toBe("#abc");
  });
});
