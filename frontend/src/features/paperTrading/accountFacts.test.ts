import { describe, expect, test } from "vitest";

import { RAW_BLOCKED_RISK, RAW_SNAPSHOT, RUNNING_DETAIL } from "@/test/paperFixtures";
import { paperSnapshotSchema, type PaperSnapshot } from "@/types/paperTrading";

import {
  listBalanceFacts,
  listExposureFacts,
  listExposureRows,
  listMarginFacts,
  listRiskStateFacts,
  resolveRiskBlock,
} from "./accountFacts";

const SNAPSHOT = paperSnapshotSchema.parse(RAW_SNAPSHOT);
/** 儲存的快照裡什麼欄位都沒有。 */
const EMPTY_SNAPSHOT: PaperSnapshot = paperSnapshotSchema.parse({});
const EXPOSURE = paperSnapshotSchema.parse({ exposure: {} }).exposure;
const RISK = paperSnapshotSchema.parse({ risk: {} }).risk;

function valueOf(facts: readonly { label: string; value: string }[], label: string) {
  return facts.find((fact) => fact.label === label)?.value;
}

describe("listBalanceFacts", () => {
  test("lists balance, equity and every kind of profit and loss", () => {
    expect(listBalanceFacts(SNAPSHOT)).toEqual([
      { label: "餘額 Account Balance", value: "10,120.50" },
      { label: "權益 Equity", value: "10,168.25" },
      { label: "已實現損益 Realized PnL", value: "+120.50" },
      { label: "未實現損益 Unrealized PnL", value: "+47.75" },
      { label: "當日損益 Daily PnL", value: "+18.25（+0.18%，2026-12-26 UTC）" },
      { label: "總損益", value: "+168.25" },
      { label: "報酬率", value: "+1.68%" },
      { label: "起始資金", value: "10,000.00" },
    ]);
  });

  test("shows dashes, never zeros, for values the snapshot does not have", () => {
    const values = listBalanceFacts(EMPTY_SNAPSHOT).map((fact) => fact.value);

    expect(values).toEqual(["—", "—", "—", "—", "—", "—", "—", "—"]);
  });

  test("shows the daily amount alone when the percentage and the day are missing", () => {
    const facts = listBalanceFacts({ ...EMPTY_SNAPSHOT, daily_pnl: -12.5 });

    expect(valueOf(facts, "當日損益 Daily PnL")).toBe("-12.50");
  });

  test("shows only the details the snapshot has next to the daily amount", () => {
    const facts = listBalanceFacts({ ...EMPTY_SNAPSHOT, daily_pnl: -12.5, day: "2026-12-26" });

    expect(valueOf(facts, "當日損益 Daily PnL")).toBe("-12.50（2026-12-26 UTC）");
  });
});

describe("listMarginFacts", () => {
  test("lists margin and how many positions, orders and trades there are", () => {
    expect(listMarginFacts(SNAPSHOT)).toEqual([
      { label: "已用保證金", value: "2,043.52" },
      { label: "可用保證金", value: "8,124.73" },
      { label: "還持有的部位 Open Positions", value: "1" },
      { label: "等待成交的進場單", value: "1" },
      { label: "已出場的交易 Closed Positions", value: "3" },
      { label: "當日開始時的權益", value: "10,150.00" },
    ]);
  });

  test("shows dashes for counts the snapshot does not have", () => {
    expect(listMarginFacts(EMPTY_SNAPSHOT).every((fact) => fact.value === "—")).toBe(true);
  });
});

describe("exposure", () => {
  test("lists the totals for positions and pending orders", () => {
    expect(listExposureFacts(SNAPSHOT.exposure!)).toEqual([
      { label: "曝險比例 exposure_pct", value: "60.29%" },
      { label: "持倉的名目金額", value: "6,130.55" },
      { label: "掛單的名目金額", value: "3,020.10" },
      { label: "持倉的風險（打到停損）", value: "80.75" },
      { label: "掛單的風險（打到停損）", value: "40.20" },
    ]);
  });

  test("lists each position and pending order", () => {
    expect(listExposureRows(SNAPSHOT.exposure!)).toEqual([
      {
        key: "ETH-USDT-SWAP-long-0",
        symbol: "ETH-USDT-SWAP",
        direction: "做多 Long",
        kind: "持倉",
        notional: "6,130.55",
        risk: "80.75",
      },
      {
        key: "BTC-USDT-SWAP-short-1",
        symbol: "BTC-USDT-SWAP",
        direction: "做空 Short",
        kind: "掛單",
        notional: "3,020.10",
        risk: "40.20",
      },
    ]);
  });

  test("has no rows when the stored exposure has no item list", () => {
    expect(listExposureRows(EXPOSURE!)).toEqual([]);
  });

  test("shows dashes for an item whose fields are missing", () => {
    const exposure = paperSnapshotSchema.parse({ exposure: { items: [{}] } }).exposure;

    expect(listExposureRows(exposure!)).toEqual([
      { key: "--0", symbol: "—", direction: "—", kind: "—", notional: "—", risk: "—" },
    ]);
  });
});

describe("risk state", () => {
  test("lists drawdown, daily loss and losing streak", () => {
    expect(listRiskStateFacts(SNAPSHOT.risk!)).toEqual([
      { label: "目前回撤 drawdown_pct", value: "0.31%" },
      { label: "權益高點", value: "10,200.00" },
      { label: "當日虧損 daily_loss_pct", value: "0.00%" },
      { label: "連續虧損", value: "1" },
      { label: "最近一次虧損", value: "2026-12-25 14:35 UTC" },
      { label: "停止交易的時間 halted_at", value: "—" },
      { label: "當日虧損鎖定的日期", value: "—" },
    ]);
  });

  test("shows dashes when the stored risk state is empty", () => {
    expect(listRiskStateFacts(RISK!).every((fact) => fact.value === "—")).toBe(true);
  });

  test("names the limit that is blocking new positions and keeps the backend's detail", () => {
    const risk = paperSnapshotSchema.parse({ risk: RAW_BLOCKED_RISK }).risk;

    expect(resolveRiskBlock(risk)).toEqual({
      label: "當日虧損達到上限",
      detail: "當日虧損 3.20% 已達上限 3.00%，今天不再開新部位",
    });
    expect(valueOf(listRiskStateFacts(risk!), "當日虧損鎖定的日期")).toBe("2026-12-26 UTC");
  });

  test.each([
    ["nothing is blocked", RUNNING_DETAIL.snapshot?.risk ?? null],
    ["the snapshot has no risk state", null],
  ])("reports no block when %s", (_label, risk) => {
    expect(resolveRiskBlock(risk)).toBeNull();
  });
});
