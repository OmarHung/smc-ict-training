import type { Fact } from "@/components/FactList";
import { formatMoney, formatScore } from "@/features/backtesting/backtestFormat";
import { formatEvidenceValue, listPlanFacts } from "@/features/backtesting/tradeFacts";
import { EMPTY_VALUE, formatDecimal, formatUtcMinute } from "@/lib/format";
import type { PaperCheck, PaperSignalDetail, PaperTrade } from "@/types/paperTrading";

import { decimalOrEmpty } from "./paperFormat";
import { describeCheckName, describeSignalDecision } from "./paperLabels";

/**
 * 模擬交易的交易與訊號展開之後的內容，整理成清單。
 * 這裡只把後端的值整理成文字；沒有的值是破折號，不補任何預設值。
 */

/** 已經出場的交易只有這一個停損可以說：進場時的那一個。 */
const ENTRY_STOP_LABEL = "進場時的停損";

/**
 * 交易的計畫與部位大小。出場之後還持有的口數（`contracts`）是 0，所以交易的大小用一開始的口數。
 *
 * 停損只列「進場時的停損」：後端對已經出場的交易，`initial_stop_loss` 與 `stop_loss` 存的都是進場時的停損
 * （引擎沒有保留出場前最後的停損），所以這裡不能有「最後的停損」。保本或移動停損之後的停損，
 * 只有還持有的部位看得到（PositionsPanel）。
 */
export function listPaperPlanFacts(trade: PaperTrade): Fact[] {
  const facts = listPlanFacts({ ...trade, contracts: trade.initial_contracts });
  return facts.map((fact) =>
    fact.label === "停損"
      ? { label: ENTRY_STOP_LABEL, value: formatDecimal(trade.initial_stop_loss) }
      : fact,
  );
}

/** 訊號的決定與下單的大小。沒有進場的訊號沒有大小（破折號）。 */
export function listSignalFacts(signal: PaperSignalDetail): Fact[] {
  return [
    { label: "決定", value: describeSignalDecision(signal) },
    { label: "規則引擎的判定 setup_status", value: signal.setup_status },
    { label: "定義版本", value: signal.definition_version },
    { label: "Setup 成立時間", value: formatUtcMinute(signal.detected_at) },
    { label: "Setup 到期時間", value: formatUtcMinute(signal.expires_at) },
    { label: "計畫的進場價", value: formatDecimal(signal.entry_price) },
    { label: "計畫的停損", value: formatDecimal(signal.stop_loss) },
    { label: "計畫的停利", value: formatDecimal(signal.take_profit) },
    { label: "口數", value: decimalOrEmpty(signal.contracts) },
    { label: "名目金額", value: formatMoney(signal.notional) },
    { label: "保證金", value: formatMoney(signal.margin) },
    { label: "打到停損的虧損（含預估成本）", value: formatMoney(signal.risk_amount) },
    { label: "風險預算", value: formatMoney(signal.risk_budget) },
    { label: "模型分數", value: formatScore(signal.score) },
    { label: "分數門檻", value: formatScore(signal.threshold) },
    { label: "給分的模型", value: signal.scored_by ?? EMPTY_VALUE },
  ];
}

/** 一項檢查在畫面上的樣子。 */
export interface CheckRow {
  key: string;
  name: string;
  /** 通過與否；後端沒有記錄時是 null。 */
  passed: boolean | null;
  detail: string | null;
  scope: string | null;
}

/** 決策或風險限制的每一項檢查，依後端記錄的順序。 */
export function listCheckRows(checks: readonly PaperCheck[]): CheckRow[] {
  return checks.map((check, index) => ({
    key: `${check.name ?? ""}-${index}`,
    name: check.name === null ? EMPTY_VALUE : describeCheckName(check.name),
    passed: check.passed,
    detail: check.detail,
    scope: check.scope,
  }));
}

/** 決策當下模型看到的特徵，原樣列出。 */
export function listFeatureFacts(features: PaperSignalDetail["features"]): Fact[] {
  return Object.entries(features ?? {}).map(([name, value]) => ({
    label: name,
    value: formatEvidenceValue(value),
  }));
}
