// @vitest-environment happy-dom
import { render, screen } from "@testing-library/react";
import { describe, expect, test } from "vitest";

import { MODEL_ID, RUNNING_DETAIL, UNGATED_MODEL_DETAIL } from "@/test/paperFixtures";
import type { PaperSessionDetail } from "@/types/paperTrading";

import { StrategyCard } from "./StrategyCard";

function facts(): Record<string, string | null | undefined> {
  return Object.fromEntries(
    screen.getAllByRole("term").map((term) => [term.textContent, term.nextElementSibling?.textContent]),
  );
}

function headings(): (string | null)[] {
  return screen.getAllByRole("heading", { level: 3 }).map((heading) => heading.textContent);
}

describe("StrategyCard", () => {
  test("names the strategy version the account is running", () => {
    render(<StrategyCard detail={RUNNING_DETAIL} />);

    expect(facts()).toMatchObject({
      "策略名稱 Active Strategy": "paper-silver-bullet",
      "版本 version": "2",
      "設定指紋 fingerprint": RUNNING_DETAIL.strategy.fingerprint,
      "策略版本編號 version_id": RUNNING_DETAIL.strategy.version_id,
      "規則引擎 rule_version": "1.4.0",
      "Setup 引擎 setup_version": "1.2.0",
      "特徵 feature_version": "1.1.0",
      "撮合引擎 engine_version": "1.1.0",
    });
  });

  test("says a rule-only strategy uses no model", () => {
    render(<StrategyCard detail={RUNNING_DETAIL} />);

    expect(screen.getByText("純規則策略：沒有使用模型過濾 Setup。")).toBeTruthy();
    expect(facts()["模型名稱 Active Model"]).toBeUndefined();
    expect(screen.queryByRole("note")).toBeNull();
  });

  test("shows the model, its threshold and a warning when it did not pass the gates", () => {
    render(<StrategyCard detail={UNGATED_MODEL_DETAIL} />);

    expect(facts()).toMatchObject({
      "模型名稱 Active Model": "win-lgbm",
      模型版本: "3",
      "任務 task": "classification",
      "演算法 algorithm": "lightgbm",
      "分數門檻 threshold": "0.5500",
      "啟用門檻 passed_gates": "沒有通過",
      模型編號: MODEL_ID,
    });
    expect(screen.getByRole("note").textContent).toContain("這個帳戶只能當作研究");
  });

  test("shows a model that passed the gates without a warning", () => {
    const detail: PaperSessionDetail = {
      ...UNGATED_MODEL_DETAIL,
      model: { ...UNGATED_MODEL_DETAIL.model!, passed_gates: true },
    };
    render(<StrategyCard detail={detail} />);

    expect(facts()["啟用門檻 passed_gates"]).toBe("通過");
    expect(screen.queryByRole("note")).toBeNull();
  });

  test("says it does not know whether the model passed when the backend sent no model", () => {
    render(<StrategyCard detail={{ ...UNGATED_MODEL_DETAIL, model: null }} />);

    expect(screen.getByRole("note").textContent).toBe(
      "這個策略指定了模型，但後端沒有回報模型的內容：不知道它有沒有通過啟用門檻。",
    );
    expect(facts()).toMatchObject({
      "模型編號 model_id": MODEL_ID,
      "分數門檻 threshold": "0.5500",
    });
    expect(facts()["啟用門檻 passed_gates"]).toBeUndefined();
  });

  test("shows the settings the account actually runs with", () => {
    render(<StrategyCard detail={RUNNING_DETAIL} />);

    expect(headings()).toEqual([
      "使用中的策略 Active Strategy",
      "使用中的模型 Active Model",
      "LLM 旁觀 Observations",
      "撮合與交易成本 Execution & Costs",
      "帳戶設定 Account",
      "風險限制 Risk Limits",
    ]);
    expect(facts()).toMatchObject({
      "撮合時間框架 timeframe": "5m",
      "進場方式 entry_order": "限價單 Limit",
      "Taker 手續費 taker_fee_pct": "0.05%",
      "滑價 slippage_pct": "0.02%",
      "起始資金 initial_equity": "10,000.00",
      "槓桿 leverage": "3 倍",
      "槓桿上限 max_leverage": "5 倍",
      "每日虧損上限 max_daily_loss_pct": "3%",
    });
  });

  test("never calls the account a backtest", () => {
    const { container } = render(<StrategyCard detail={RUNNING_DETAIL} />);

    expect(container.textContent).not.toContain("回測");
  });
});
