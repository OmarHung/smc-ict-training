// @vitest-environment happy-dom
import { render, screen } from "@testing-library/react";
import { describe, expect, test } from "vitest";

import { RUNNING_DETAIL, UNGATED_MODEL_DETAIL } from "@/test/paperFixtures";

import {
  AsOfNote,
  NoDataYet,
  SimulationNotice,
  SmallSampleNotice,
  UngatedModelNotice,
} from "./PaperNotices";

describe("SimulationNotice", () => {
  test("states that every fill is simulated and nothing is sent to an exchange", () => {
    render(<SimulationNotice liveTradingEnabled={false} />);

    const notice = screen.getByRole("note", { name: "模擬交易的聲明" });
    expect(notice.textContent).toContain(
      "這是模擬交易：成交全部是模擬的，系統沒有實盤下單功能，不會送出任何真實的委託。",
    );
  });

  test("states how orders are matched, what moment the figures are for and that costs are deducted", () => {
    render(<SimulationNotice liveTradingEnabled={false} />);

    const points = screen.getAllByRole("listitem").map((item) => item.textContent);
    expect(points).toEqual([
      "撮合只在 K 線收盤之後進行，不是逐筆（tick）撮合：同一根 K 線裡價格的先後是依固定規則假設的，實際市場的成交可能不同。",
      "帳戶的數字是「處理到 as_of 那一刻」的樣子，不是即時報價。",
      "所有績效都已扣除手續費、滑價與點差、資金費率；模擬的結果不代表實際交易會得到相同的結果。",
    ]);
  });

  test.each([false, null])("raises no alarm when live trading is reported as %s", (enabled) => {
    render(<SimulationNotice liveTradingEnabled={enabled} />);

    expect(screen.queryByRole("alert")).toBeNull();
  });

  test("points it out when the backend reports that live trading is enabled", () => {
    render(<SimulationNotice liveTradingEnabled />);

    expect(screen.getByRole("alert").textContent).toBe(
      "後端回報 live_trading_enabled 為 true：這與本系統「沒有實盤下單」的設計不符，請先確認後端的設定。",
    );
  });
});

describe("SmallSampleNotice", () => {
  test("says the statistics are not evidence when there are fewer than thirty trades", () => {
    render(<SmallSampleNotice isSmallSample />);

    expect(screen.getByRole("note").textContent).toBe(
      "樣本太少已經出場的交易不到 30 筆：勝率、平均 R 與報酬率的不確定性很大，這些統計不能當作策略有效或無效的證據。",
    );
  });

  test("shows nothing once there are enough trades", () => {
    const { container } = render(<SmallSampleNotice isSmallSample={false} />);

    expect(container.textContent).toBe("");
  });
});

describe("UngatedModelNotice", () => {
  test("says the account is research only when its model did not pass the gates", () => {
    render(<UngatedModelNotice model={UNGATED_MODEL_DETAIL.model} />);

    expect(screen.getByRole("note").textContent).toBe(
      "模型未通過啟用門檻模型 win-lgbm 沒有通過啟用門檻（在測試集上沒有比基準好）：這個帳戶只能當作研究，不能當作模型有效的依據。",
    );
  });

  test.each([
    ["the strategy uses no model", RUNNING_DETAIL.model],
    ["the model passed the gates", { ...UNGATED_MODEL_DETAIL.model!, passed_gates: true }],
  ])("shows nothing when %s", (_label, model) => {
    const { container } = render(<UngatedModelNotice model={model} />);

    expect(container.textContent).toBe("");
  });
});

describe("AsOfNote", () => {
  test("says which moment the content is for and that it is not a live quote", () => {
    render(<AsOfNote asOf="2026-12-26T05:00:00Z" />);

    expect(screen.getByRole("note").textContent).toBe(
      "以下是處理到 2026-12-26 05:00 UTC 的內容，不是即時報價。",
    );
  });

  test("shows nothing before the first candle has been processed", () => {
    const { container } = render(<AsOfNote asOf={null} />);

    expect(container.textContent).toBe("");
  });
});

describe("NoDataYet", () => {
  test("says there is no data yet instead of showing a zero", () => {
    render(<NoDataYet>第一根 K 線收盤之後才會有內容。</NoDataYet>);

    expect(screen.getByRole("status").textContent).toBe(
      "還沒有資料：第一根 K 線收盤之後才會有內容。",
    );
  });
});
