import type { ReactNode } from "react";

import { StatusBadge } from "@/components/StatusBadge";
import { SMALL_SAMPLE_TRADES } from "@/features/backtesting/groupMetricRows";
import { formatUtcMinute } from "@/lib/format";
import type { PaperModel } from "@/types/paperTrading";

/**
 * 模擬交易的數字旁邊一定要有的說明：這是模擬的、撮合怎麼做、數字是哪一刻的、
 * 樣本夠不夠，以及模型有沒有通過啟用門檻。這些說明一律展開，不可以收起來或省略。
 */

/**
 * 後端判定「樣本太少」的門檻：模擬交易與回測用的是同一個常數（MIN_TRADES_FOR_STATISTICS），
 * 所以前端也只有一份，從回測那邊拿。
 */
export { SMALL_SAMPLE_TRADES };

type SimulationNoticeProps = {
  /** 後端回報的 `live_trading_enabled`；選項還沒有取得時是 null。 */
  liveTradingEnabled: boolean | null;
};

/**
 * 頁面最上面、一律看得到的聲明：成交全部是模擬的、系統沒有實盤下單功能、撮合只看收盤的 K 線。
 * 後端回報啟用了實盤交易時不沿用平常的說法，直接指出來。
 */
export function SimulationNotice({ liveTradingEnabled }: SimulationNoticeProps) {
  return (
    <section
      aria-label="模擬交易的聲明"
      className="flex flex-col gap-2 rounded-card border border-rule bg-surface px-card py-4"
      role="note"
    >
      <p className="flex flex-wrap items-center gap-x-3 gap-y-1 text-ink">
        <StatusBadge label="模擬 Simulated" tone="warning" />
        這是模擬交易：成交全部是模擬的，系統沒有實盤下單功能，不會送出任何真實的委託。
      </p>
      <ul className="flex list-disc flex-col gap-1 pl-5 text-small text-secondary">
        <li>
          撮合只在 K 線收盤之後進行，不是逐筆（tick）撮合：同一根 K
          線裡價格的先後是依固定規則假設的，實際市場的成交可能不同。
        </li>
        <li>
          帳戶的數字是「處理到 <span className="figure">as_of</span>{" "}
          那一刻」的樣子，不是即時報價。
        </li>
        <li>所有績效都已扣除手續費、滑價與點差、資金費率；模擬的結果不代表實際交易會得到相同的結果。</li>
      </ul>
      {liveTradingEnabled === true && (
        <p className="text-small text-negative" role="alert">
          後端回報 <span className="figure">live_trading_enabled</span>{" "}
          為 true：這與本系統「沒有實盤下單」的設計不符，請先確認後端的設定。
        </p>
      )}
    </section>
  );
}

/** 交易不到 30 筆時：統計量照實顯示，但要說清楚它們不能當作證據。 */
export function SmallSampleNotice({ isSmallSample }: { isSmallSample: boolean }) {
  if (!isSmallSample) {
    return null;
  }
  return (
    <p className="flex flex-wrap items-center gap-x-3 gap-y-1 text-small text-warning" role="note">
      <StatusBadge label="樣本太少" tone="warning" />
      已經出場的交易不到 {SMALL_SAMPLE_TRADES}{" "}
      筆：勝率、平均 R 與報酬率的不確定性很大，這些統計不能當作策略有效或無效的證據。
    </p>
  );
}

/** 模型沒有通過啟用門檻：只能當作研究。通過的模型不顯示任何東西。 */
export function UngatedModelNotice({ model }: { model: PaperModel | null }) {
  if (model === null || model.passed_gates) {
    return null;
  }
  return (
    <p className="flex flex-wrap items-center gap-x-3 gap-y-1 text-small text-warning" role="note">
      <StatusBadge label="模型未通過啟用門檻" tone="warning" />
      模型 <span className="figure">{model.name}</span>{" "}
      沒有通過啟用門檻（在測試集上沒有比基準好）：這個帳戶只能當作研究，不能當作模型有效的依據。
    </p>
  );
}

/** 下面的內容是哪一刻的；還沒處理過任何一根 K 線時不顯示。 */
export function AsOfNote({ asOf }: { asOf: string | null }) {
  if (asOf === null) {
    return null;
  }
  return (
    <p className="text-small text-secondary" role="note">
      以下是處理到 <span className="figure">{formatUtcMinute(asOf)}</span> 的內容，不是即時報價。
    </p>
  );
}

/** 還沒有資料時的說明：不顯示 0，也不顯示任何示範用的數字。 */
export function NoDataYet({ children }: { children: ReactNode }) {
  return (
    <p className="px-card pb-card text-muted" role="status">
      還沒有資料：{children}
    </p>
  );
}
