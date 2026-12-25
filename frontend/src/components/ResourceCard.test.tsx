// @vitest-environment happy-dom
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test, vi } from "vitest";

import type { ResourceView } from "@/lib/resourceView";
import { BACKEND_UNREACHABLE, LAST_SUCCESS_AT } from "@/test/fixtures";

import { ResourceCard } from "./ResourceCard";

function renderCard(view: ResourceView<readonly string[]>, onRetry = vi.fn()) {
  return render(
    <ResourceCard
      aside={(items) => <p>共 {items.length} 筆</p>}
      errorTitle="無法取得清單"
      onRetry={onRetry}
      title="清單"
      view={view}
    >
      {(items) => <p>{items === null ? "佔位" : items.join("、")}</p>}
    </ResourceCard>,
  );
}

describe("ResourceCard", () => {
  test("lets the content draw its own placeholder while loading", () => {
    renderCard({ kind: "loading" });

    expect(screen.getByText("佔位")).toBeTruthy();
    expect(screen.getByRole("region", { name: "清單" }).getAttribute("aria-busy")).toBe("true");
    expect(screen.queryByText(/共/)).toBeNull();
  });

  test("shows the data and the summary beside the title once loaded", () => {
    renderCard({ kind: "ready", data: ["a", "b"], refreshError: null });

    expect(screen.getByText("a、b")).toBeTruthy();
    expect(screen.getByText("共 2 筆")).toBeTruthy();
    expect(screen.getByRole("region", { name: "清單" }).getAttribute("aria-busy")).toBe("false");
  });

  test("explains the failure and offers a retry instead of showing content", async () => {
    const user = userEvent.setup();
    const onRetry = vi.fn();
    renderCard({ kind: "error", error: BACKEND_UNREACHABLE, lastSuccessAt: LAST_SUCCESS_AT }, onRetry);

    await user.click(screen.getByRole("button", { name: "重試" }));

    expect(screen.getByText("無法取得清單")).toBeTruthy();
    expect(screen.getByText("BACKEND_UNREACHABLE · HTTP 502")).toBeTruthy();
    expect(screen.queryByText("佔位")).toBeNull();
    expect(onRetry).toHaveBeenCalledOnce();
  });

  test("keeps showing earlier data and says it could not be refreshed", () => {
    renderCard({ kind: "ready", data: ["a"], refreshError: BACKEND_UNREACHABLE });

    expect(screen.getByText("a")).toBeTruthy();
    expect(screen.getByText(/無法更新，顯示的是先前取得的資料/)).toBeTruthy();
  });
});
