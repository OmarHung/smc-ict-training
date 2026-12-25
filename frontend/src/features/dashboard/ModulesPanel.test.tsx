// @vitest-environment happy-dom
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test, vi } from "vitest";

import type { ResourceView } from "@/lib/resourceView";
import { BACKEND_UNREACHABLE, SYSTEM_INFO } from "@/test/fixtures";
import type { ModuleInfo, SystemInfo } from "@/types/system";

import { ModulesPanel } from "./ModulesPanel";

function ready(modules: ModuleInfo[] = SYSTEM_INFO.modules): ResourceView<SystemInfo> {
  return { kind: "ready", data: { ...SYSTEM_INFO, modules }, refreshError: null };
}

const TITLE = "模組路線圖 Roadmap";

function panel(): HTMLElement {
  return screen.getByRole("region", { name: TITLE });
}

/** 標題列右側的內容（進度）。沒有顯示時為 null。 */
function headingAside(): string | null {
  return screen.getByRole("heading", { name: TITLE }).nextElementSibling?.textContent ?? null;
}

describe("ModulesPanel", () => {
  test("shows each module's phase, status and name, ordered by phase", () => {
    render(<ModulesPanel onRetry={vi.fn()} view={ready()} />);

    const cells = screen.getAllByRole("listitem").map((cell) => cell.textContent);
    expect(cells).toEqual([
      "Phase 1可用Project Foundation",
      "Phase 2規劃中Market Data Engine",
      "Phase 3開發中SMC / ICT Rule Engine",
    ]);
  });

  test("counts the available modules from the list", () => {
    render(<ModulesPanel onRetry={vi.fn()} view={ready()} />);

    expect(headingAside()).toBe("1 / 3 可用");
  });

  test("renders no module as a link", () => {
    render(<ModulesPanel onRetry={vi.fn()} view={ready()} />);

    expect(screen.queryAllByRole("link")).toHaveLength(0);
  });

  test("says so when the backend reports no modules", () => {
    render(<ModulesPanel onRetry={vi.fn()} view={ready([])} />);

    expect(screen.getByText("後端沒有回報任何模組。")).toBeTruthy();
    expect(headingAside()).toBeNull();
  });

  test("shows no modules and no count while loading", () => {
    render(<ModulesPanel onRetry={vi.fn()} view={{ kind: "loading" }} />);

    expect(panel().getAttribute("aria-busy")).toBe("true");
    expect(screen.queryAllByRole("listitem")).toHaveLength(0);
    expect(screen.queryByText(/Phase/)).toBeNull();
    expect(headingAside()).toBeNull();
  });

  test("shows the error instead of a roadmap when the backend is unreachable", async () => {
    const user = userEvent.setup();
    const onRetry = vi.fn();
    render(
      <ModulesPanel
        onRetry={onRetry}
        view={{ kind: "error", error: BACKEND_UNREACHABLE, lastSuccessAt: null }}
      />,
    );

    await user.click(screen.getByRole("button", { name: "重試" }));

    expect(screen.getByText("無法取得模組清單")).toBeTruthy();
    expect(screen.queryByText(/Phase/)).toBeNull();
    expect(onRetry).toHaveBeenCalledOnce();
  });

  test("keeps the earlier roadmap and flags it as stale when a refresh fails", () => {
    render(
      <ModulesPanel
        onRetry={vi.fn()}
        view={{ kind: "ready", data: SYSTEM_INFO, refreshError: BACKEND_UNREACHABLE }}
      />,
    );

    expect(screen.getAllByRole("listitem")).toHaveLength(3);
    expect(screen.getByRole("status").textContent).toContain("無法更新");
  });
});
