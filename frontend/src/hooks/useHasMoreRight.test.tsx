// @vitest-environment happy-dom
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, test } from "vitest";

import { useHasMoreRight } from "./useHasMoreRight";

function Scroller({ width }: { width: number }) {
  const { ref, hasMore } = useHasMoreRight();
  const measured = (element: HTMLDivElement | null) => {
    if (element !== null) {
      Object.defineProperty(element, "scrollWidth", { value: width, configurable: true });
      Object.defineProperty(element, "clientWidth", { value: 300, configurable: true });
    }
  };
  return (
    <>
      <div
        data-testid="scroller"
        ref={(element) => {
          measured(element);
          return ref(element);
        }}
      >
        <span />
      </div>
      <p>{hasMore ? "還有" : "到底"}</p>
    </>
  );
}

describe("useHasMoreRight", () => {
  test("ignores the rounding error of a zoomed page", () => {
    render(<Scroller width={302} />);

    expect(screen.getByText("到底")).toBeTruthy();
  });

  test("follows the scroll position", () => {
    render(<Scroller width={500} />);
    const scroller = screen.getByTestId("scroller");

    expect(screen.getByText("還有")).toBeTruthy();
    Object.defineProperty(scroller, "scrollLeft", { value: 200, configurable: true });
    fireEvent.scroll(scroller);
    expect(screen.getByText("到底")).toBeTruthy();
  });
});
