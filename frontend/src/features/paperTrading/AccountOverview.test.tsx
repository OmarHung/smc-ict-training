// @vitest-environment happy-dom
import { render, screen, within } from "@testing-library/react";
import { describe, expect, test } from "vitest";

import {
  NEW_DETAIL,
  RAW_BLOCKED_RISK,
  RAW_RUNNING_DETAIL,
  RAW_SNAPSHOT,
  RUNNING_DETAIL,
} from "@/test/paperFixtures";
import { paperSessionDetailSchema, type PaperSessionDetail } from "@/types/paperTrading";

import { AccountOverview } from "./AccountOverview";

/** 帳戶，快照換成指定的內容（走真正的解析）。 */
function detailWith(snapshot: unknown): PaperSessionDetail {
  return paperSessionDetailSchema.parse({ ...RAW_RUNNING_DETAIL, snapshot });
}

function facts(): Record<string, string | null | undefined> {
  return Object.fromEntries(
    screen.getAllByRole("term").map((term) => [term.textContent, term.nextElementSibling?.textContent]),
  );
}

function exposureRows(): (string | null)[][] {
  return within(screen.getByRole("group", { name: "曝險明細" }))
    .getAllByRole("row")
    .map((row) =>
      within(row)
        .queryAllByRole("cell")
        .map((cell) => cell.textContent),
    )
    .filter((cells) => cells.length > 0);
}

describe("AccountOverview", () => {
  test("says there is no data yet, without any figure, before the first candle", () => {
    render(<AccountOverview detail={NEW_DETAIL} />);

    expect(screen.getByRole("status").textContent).toBe(
      "還沒有資料：這個帳戶還沒處理過任何一根 K 線，第一根撮合 K 線收盤之後才會有餘額、權益與損益。",
    );
    expect(screen.queryAllByRole("term")).toEqual([]);
    expect(screen.getByRole("region", { name: "帳戶總覽 Account" }).textContent).not.toMatch(/\d/);
  });

  test("shows balance, equity and every kind of profit and loss from the snapshot", () => {
    render(<AccountOverview detail={RUNNING_DETAIL} />);

    expect(facts()).toMatchObject({
      "餘額 Account Balance": "10,120.50",
      "權益 Equity": "10,168.25",
      "已實現損益 Realized PnL": "+120.50",
      "未實現損益 Unrealized PnL": "+47.75",
      "當日損益 Daily PnL": "+18.25（+0.18%，2026-12-26 UTC）",
      總損益: "+168.25",
      報酬率: "+1.68%",
      起始資金: "10,000.00",
    });
  });

  test("shows margin and how many positions, pending orders and closed trades there are", () => {
    render(<AccountOverview detail={RUNNING_DETAIL} />);

    expect(facts()).toMatchObject({
      已用保證金: "2,043.52",
      可用保證金: "8,124.73",
      "還持有的部位 Open Positions": "1",
      等待成交的進場單: "1",
      "已出場的交易 Closed Positions": "3",
      當日開始時的權益: "10,150.00",
    });
  });

  test("shows the total exposure and each position and pending order behind it", () => {
    render(<AccountOverview detail={RUNNING_DETAIL} />);

    expect(facts()).toMatchObject({
      "曝險比例 exposure_pct": "60.29%",
      持倉的名目金額: "6,130.55",
      掛單的名目金額: "3,020.10",
      "持倉的風險（打到停損）": "80.75",
      "掛單的風險（打到停損）": "40.20",
    });
    expect(exposureRows()).toEqual([
      ["ETH-USDT-SWAP", "做多 Long", "持倉", "6,130.55", "80.75"],
      ["BTC-USDT-SWAP", "做空 Short", "掛單", "3,020.10", "40.20"],
    ]);
  });

  test("shows the risk state without a block notice when nothing is blocked", () => {
    render(<AccountOverview detail={RUNNING_DETAIL} />);

    expect(facts()).toMatchObject({
      "目前回撤 drawdown_pct": "0.31%",
      權益高點: "10,200.00",
      "當日虧損 daily_loss_pct": "0.00%",
      連續虧損: "1",
      最近一次虧損: "2026-12-25 14:35 UTC",
      "停止交易的時間 halted_at": "—",
      當日虧損鎖定的日期: "—",
    });
    expect(screen.queryByText("風險限制成立")).toBeNull();
  });

  test("says which risk limit is keeping the account from opening positions", () => {
    render(<AccountOverview detail={detailWith({ ...RAW_SNAPSHOT, risk: RAW_BLOCKED_RISK })} />);

    const notice = screen.getByText("風險限制成立").closest('[role="note"]');
    expect(notice?.textContent).toBe(
      "風險限制成立目前不開新部位：當日虧損達到上限當日虧損 3.20% 已達上限 3.00%，今天不再開新部位",
    );
    expect(facts()["當日虧損鎖定的日期"]).toBe("2026-12-26 UTC");
  });

  test("names the limit even when the backend gave no explanation", () => {
    const risk = { ...RAW_BLOCKED_RISK, blocked_detail: null };
    render(<AccountOverview detail={detailWith({ ...RAW_SNAPSHOT, risk })} />);

    expect(screen.getByText("風險限制成立").closest('[role="note"]')?.textContent).toBe(
      "風險限制成立目前不開新部位：當日虧損達到上限",
    );
  });

  test("states the moment the figures are for and that costs are already deducted", () => {
    render(<AccountOverview detail={RUNNING_DETAIL} />);

    expect(screen.getAllByRole("note").map((note) => note.textContent)).toEqual([
      "以下是處理到 2026-12-26 05:00 UTC 的內容，不是即時報價。",
      "所有金額已扣除交易成本（手續費、滑價與點差、資金費率）；成交全部是模擬的。",
    ]);
  });

  test("falls back to the account's own moment when the snapshot does not carry one", () => {
    const snapshot = { ...RAW_SNAPSHOT, as_of: null };
    render(<AccountOverview detail={detailWith(snapshot)} />);

    expect(screen.getAllByRole("note")[0]?.textContent).toBe(
      "以下是處理到 2026-12-26 05:00 UTC 的內容，不是即時報價。",
    );
  });

  test("shows a dash, never a zero, for whatever the stored snapshot is missing", () => {
    render(<AccountOverview detail={detailWith({ balance: 10120.5 })} />);

    expect(facts()).toMatchObject({
      "餘額 Account Balance": "10,120.50",
      "權益 Equity": "—",
      "未實現損益 Unrealized PnL": "—",
      "當日損益 Daily PnL": "—",
      報酬率: "—",
      "還持有的部位 Open Positions": "—",
    });
    expect(screen.getByText("帳戶快照沒有曝險的內容（沒有資料）。")).toBeTruthy();
    expect(screen.getByText("帳戶快照沒有風險狀態的內容（沒有資料）。")).toBeTruthy();
    expect(screen.queryByRole("group", { name: "曝險明細" })).toBeNull();
  });

  test("says there is no exposure when nothing is open or pending", () => {
    const exposure = { ...RAW_SNAPSHOT.exposure, items: [] };
    render(<AccountOverview detail={detailWith({ ...RAW_SNAPSHOT, exposure })} />);

    expect(screen.getByText("目前沒有任何部位或掛單，沒有曝險。")).toBeTruthy();
  });

  test("does not use the colours of profit or loss for any figure", () => {
    const { container } = render(<AccountOverview detail={RUNNING_DETAIL} />);

    expect(container.querySelector(".text-positive-ink, .text-negative")).toBeNull();
  });
});
