// @vitest-environment happy-dom
import { render, screen, within } from "@testing-library/react";
import { describe, expect, test, vi } from "vitest";

import { PatternEvidenceCard } from "./PatternEvidenceCard";

vi.mock("next/link", () => import("@/test/LinkStub"));

describe("PatternEvidenceCard", () => {
  test("lists every tested pattern, starred ones first, and says a star is not a profit", () => {
    render(<PatternEvidenceCard symbol="BTC-USDT-SWAP" timeframe="4H" />);

    const rows = within(screen.getByRole("table")).getAllByRole("row").slice(1);
    expect(rows).toHaveLength(7);
    expect(rows[0].textContent).toContain("外部 BOS 帶 Displacement★ 比隨機好57.5%48.0%");
    expect(rows[0].textContent).toContain("不能確認有賺174 次（次數少）");
    expect(screen.getByText(/不代表會賺；打平大約需要 53.0%/)).toBeTruthy();
  });

  test("says so when the timeframe was never tested", () => {
    render(<PatternEvidenceCard symbol="BTC-USDT-SWAP" timeframe="15m" />);

    expect(screen.queryByRole("table")).toBeNull();
    expect(screen.getByText(/BTC-USDT-SWAP 15m 沒有檢驗數字/)).toBeTruthy();
  });
});
