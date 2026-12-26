import { DetailSection } from "@/components/DetailList";
import { FactList } from "@/components/FactList";
import { StatusBadge } from "@/components/StatusBadge";
import { FactsOrNote, SetupEvidence } from "@/features/backtesting/TradeDetail";
import type { StatusTone } from "@/lib/status";
import type { PaperCheck, PaperSignalDetail } from "@/types/paperTrading";

import { listCheckRows, listFeatureFacts, listSignalFacts, type CheckRow } from "./paperTradeFacts";

/** 通過的檢查用中性色、沒過的用琥珀色；綠與紅不用在這裡，檢查通過不代表交易會賺錢。 */
function describeResult(passed: boolean | null): { label: string; tone: StatusTone } {
  if (passed === null) {
    return { label: "沒有記錄", tone: "muted" };
  }
  return passed ? { label: "通過", tone: "neutral" } : { label: "沒過", tone: "warning" };
}

function CheckItem({ row }: { row: CheckRow }) {
  return (
    <li className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
      <StatusBadge {...describeResult(row.passed)} />
      <span className="text-ink">{row.name}</span>
      {row.scope !== null && <span className="figure text-small text-muted">{row.scope}</span>}
      {row.detail !== null && <span className="break-words text-secondary">{row.detail}</span>}
    </li>
  );
}

type CheckListProps = {
  /** 清單的名稱，給輔助科技用。 */
  label: string;
  checks: readonly PaperCheck[];
  emptyNote: string;
};

/** 每一項檢查通過了沒有，以及後端記錄的說明。 */
export function CheckList({ label, checks, emptyNote }: CheckListProps) {
  const rows = listCheckRows(checks);
  if (rows.length === 0) {
    return <p className="text-muted">{emptyNote}</p>;
  }
  return (
    <ul aria-label={label} className="flex flex-col gap-2">
      {rows.map((row) => (
        <CheckItem key={row.key} row={row} />
      ))}
    </ul>
  );
}

/**
 * 一個訊號為什麼進場（或沒有進場）：決定與下單的大小、決策與風險限制的每一項檢查、
 * Setup 成立當下規則引擎的輸出，以及模型看到的特徵。內容完全來自後端記錄的決策。
 */
export function SignalEvidence({ signal }: { signal: PaperSignalDetail }) {
  return (
    <>
      <DetailSection heading="h4" title="決策 Decision">
        <FactList facts={listSignalFacts(signal)} />
      </DetailSection>
      <DetailSection heading="h4" title="決策的每一項檢查 Checks">
        <CheckList checks={signal.checks} emptyNote="沒有記錄決策的檢查。" label="決策的檢查" />
      </DetailSection>
      <DetailSection heading="h4" title="風險限制的檢查 Risk checks">
        <CheckList
          checks={signal.risk_checks}
          emptyNote="沒有記錄風險限制的檢查。"
          label="風險限制的檢查"
        />
      </DetailSection>
      <SetupEvidence setup={signal.setup} />
      <DetailSection heading="h4" title="決策當下的特徵 Features">
        <FactsOrNote emptyNote="沒有記錄決策當下的特徵。" facts={listFeatureFacts(signal.features)} />
      </DetailSection>
    </>
  );
}
