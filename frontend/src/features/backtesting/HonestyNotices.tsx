import { StatusBadge } from "@/components/StatusBadge";
import type { BacktestResultSummary } from "@/types/backtest";

import { formatSignedMoney, formatSignedPercent } from "./backtestFormat";
import {
  COSTS_INCLUDED_NOTE,
  describeInSample,
  describeSmallSample,
  resolveReturnTone,
  resolveVerdict,
  type ReturnTone,
} from "./backtests";

/**
 * 績效數字旁邊一定要有的說明與標記，清單與明細共用：
 * 扣了哪些成本、有沒有包含樣本內的交易、後端的提醒，以及只根據樣本外的結論。
 */

type CostNoticeProps = {
  /** 後端回報的 `costs_included`；每個策略都是 true，才能說「已扣除」。 */
  costsIncluded: boolean;
};

/** 這些績效扣掉了哪些成本。後端說沒有扣的時候直接說出來，不沿用平常的說法。 */
export function CostNotice({ costsIncluded }: CostNoticeProps) {
  if (!costsIncluded) {
    return (
      <p className="text-small text-warning" role="note">
        後端回報這份績效沒有扣除交易成本：不能當作績效的預期。
      </p>
    );
  }
  return (
    <p className="text-small text-secondary" role="note">
      以下績效皆{COSTS_INCLUDED_NOTE}。
    </p>
  );
}

type ResultProps = {
  result: BacktestResultSummary;
};

/** 「含樣本內 135 / 183 筆：績效高估」的標記；沒有樣本內的交易時不顯示。 */
export function InSampleMark({ result }: ResultProps) {
  const note = describeInSample(result);
  return note === null ? null : <StatusBadge label={note} tone="warning" />;
}

/** 「只有 5 筆交易：樣本太少」的標記；交易夠多、或完全沒有交易時不顯示。 */
export function SmallSampleMark({ result }: ResultProps) {
  const note = describeSmallSample(result);
  return note === null ? null : <StatusBadge label={note} tone="warning" />;
}

/** 沒有任何交易的策略：績效數字沒有意義，直接標出來。 */
export function NoTradesMark({ result }: ResultProps) {
  return result.trade_count === 0 ? <StatusBadge label="沒有任何交易" tone="muted" /> : null;
}

/** 綠與紅只給真的賺或賠；包含樣本內、或交易太少的正報酬用琥珀色，不用獲利的顏色。 */
const RETURN_TONE_CLASSES: Record<ReturnTone, string> = {
  positive: "text-positive-ink",
  negative: "text-negative",
  overstated: "text-warning",
  uncertain: "text-warning",
  neutral: "text-ink",
};

/** 總報酬率（已扣成本）。顏色依 `resolveReturnTone`：樣本內的績效不會用獲利的顏色。 */
export function ReturnFigure({ result }: ResultProps) {
  return (
    <span className={`figure whitespace-nowrap ${RETURN_TONE_CLASSES[resolveReturnTone(result)]}`}>
      {formatSignedPercent(result.total_return_pct)}
    </span>
  );
}

/** 淨損益（已扣成本），顏色的規則與報酬率相同。 */
export function NetProfitFigure({ result }: ResultProps) {
  return (
    <span className={`figure whitespace-nowrap ${RETURN_TONE_CLASSES[resolveReturnTone(result)]}`}>
      {formatSignedMoney(result.net_profit)}
    </span>
  );
}

/** 與基準比較的結論（只根據樣本外）。基準本身沒有結論，標示它是基準。 */
export function StrategyVerdict({ result }: ResultProps) {
  const verdict = resolveVerdict(result);
  if (verdict !== null) {
    return <StatusBadge {...verdict} />;
  }
  return (
    <span className="whitespace-nowrap text-muted">{result.is_baseline ? "基準" : "沒有結論"}</span>
  );
}

type WarningListProps = {
  /** 這些提醒是關於什麼的，例如「資料的提醒」。 */
  title: string;
  warnings: readonly string[];
};

/**
 * 後端的提醒，原樣列出。放在績效數字旁邊、一律展開：
 * 這些提醒說明數字能不能相信，不可以收起來或省略。沒有提醒時不佔位置。
 */
export function WarningList({ title, warnings }: WarningListProps) {
  if (warnings.length === 0) {
    return null;
  }
  return (
    <div
      aria-label={title}
      className="flex flex-col gap-2 rounded-chip bg-warning-bg px-3 py-2 text-warning"
      role="note"
    >
      <p className="text-small font-medium">{title}</p>
      <ul className="flex list-disc flex-col gap-1.5 pl-5 text-small break-words">
        {warnings.map((warning) => (
          <li key={warning}>{warning}</li>
        ))}
      </ul>
    </div>
  );
}
