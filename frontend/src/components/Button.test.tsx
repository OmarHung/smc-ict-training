// @vitest-environment happy-dom
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createRef } from "react";
import { describe, expect, test, vi } from "vitest";

import { Button } from "./Button";
import { PageHeader } from "./PageHeader";
import { RefreshButton } from "./RefreshButton";

describe("Button", () => {
  test("is a plain button that reports clicks", async () => {
    const user = userEvent.setup();
    const onClick = vi.fn();
    render(<Button onClick={onClick}>重試</Button>);

    await user.click(screen.getByRole("button", { name: "重試" }));

    expect(screen.getByRole("button").getAttribute("type")).toBe("button");
    expect(onClick).toHaveBeenCalledOnce();
  });

  test("submits the form it sits in when asked to", async () => {
    const user = userEvent.setup();
    const onSubmit = vi.fn((event: { preventDefault: () => void }) => event.preventDefault());
    render(
      <form onSubmit={onSubmit}>
        <Button type="submit">送出</Button>
      </form>,
    );

    await user.click(screen.getByRole("button", { name: "送出" }));

    expect(onSubmit).toHaveBeenCalledOnce();
  });

  test("hands its button element to a ref, so the caller can move the focus to it", () => {
    const ref = createRef<HTMLButtonElement>();
    render(<Button ref={ref}>取消</Button>);

    ref.current?.focus();

    expect(document.activeElement).toBe(screen.getByRole("button", { name: "取消" }));
  });

  test("ignores clicks while disabled", async () => {
    const user = userEvent.setup();
    const onClick = vi.fn();
    render(
      <Button disabled onClick={onClick}>
        送出
      </Button>,
    );

    await user.click(screen.getByRole("button", { name: "送出" }));

    expect(onClick).not.toHaveBeenCalled();
  });
});

describe("RefreshButton", () => {
  test("asks the page to reload its data", async () => {
    const user = userEvent.setup();
    const onClick = vi.fn();
    render(<RefreshButton onClick={onClick} />);

    await user.click(screen.getByRole("button", { name: "重新整理" }));

    expect(onClick).toHaveBeenCalledOnce();
  });

  test("can be disabled while there is nothing to reload", () => {
    render(<RefreshButton disabled onClick={vi.fn()} />);

    expect(screen.getByRole<HTMLButtonElement>("button", { name: "重新整理" }).disabled).toBe(true);
  });
});

describe("PageHeader", () => {
  test("shows the page title, the summary and the actions", () => {
    render(<PageHeader actions={<button type="button">動作</button>} summary="一句說明" title="頁面" />);

    expect(screen.getByRole("heading", { level: 1, name: "頁面" })).toBeTruthy();
    expect(screen.getByText("一句說明").getAttribute("aria-live")).toBe("polite");
    expect(screen.getByRole("button", { name: "動作" })).toBeTruthy();
  });

  test("renders no action area when the page has no actions", () => {
    render(<PageHeader summary="一句說明" title="頁面" />);

    expect(screen.queryByRole("button")).toBeNull();
  });
});
