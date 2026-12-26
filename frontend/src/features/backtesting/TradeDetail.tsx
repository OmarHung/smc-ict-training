"use client";

import { DetailSection } from "@/components/DetailList";
import { ErrorState } from "@/components/ErrorState";
import { FactList, type Fact } from "@/components/FactList";
import { useBacktestTrade } from "@/hooks/useBacktests";
import { EMPTY_VALUE, formatDecimal, formatUtcMinute } from "@/lib/format";
import { toResourceView } from "@/lib/resourceView";
import type { BacktestTrade, BacktestTradeDetail, TradeFill, TradeSetup } from "@/types/backtest";

import { formatMoney } from "./backtestFormat";
import { describeFillKind } from "./backtestLabels";
import {
  listConditionFacts,
  listContextFacts,
  listCostFacts,
  listEvidenceFacts,
  listPlanFacts,
  listScoreFacts,
  listSetupFacts,
} from "./tradeFacts";

const CELL = "py-1.5 pr-6 align-baseline";
const HEADER_CELL = `${CELL} text-left font-normal`;
const FIGURE_CELL = `${CELL} figure text-right text-ink`;

const FILL_HEADERS: readonly { label: string; isFigure: boolean }[] = [
  { label: "種類", isFigure: false },
  { label: "時間", isFigure: false },
  { label: "成交價", isFigure: true },
  { label: "參考價", isFigure: true },
  { label: "口數", isFigure: true },
  { label: "手續費", isFigure: true },
  { label: "吃單 / 掛單", isFigure: false },
  { label: "備註", isFigure: false },
];

type FillRowProps = {
  fill: TradeFill;
  describeKind: (code: string) => string;
};

function FillRow({ fill, describeKind }: FillRowProps) {
  return (
    <tr className="border-t border-rule">
      <td className={`${CELL} whitespace-nowrap text-ink`}>{describeKind(fill.kind)}</td>
      <td className={`${CELL} figure whitespace-nowrap text-secondary`}>
        {formatUtcMinute(fill.time)}
      </td>
      <td className={FIGURE_CELL}>{formatDecimal(fill.price)}</td>
      <td className={FIGURE_CELL}>
        {fill.reference_price === null ? EMPTY_VALUE : formatDecimal(fill.reference_price)}
      </td>
      <td className={FIGURE_CELL}>{formatDecimal(fill.contracts)}</td>
      <td className={FIGURE_CELL}>{formatMoney(fill.fee)}</td>
      <td className={`${CELL} whitespace-nowrap text-secondary`}>
        {fill.is_taker ? "吃單 Taker" : "掛單 Maker"}
      </td>
      <td className={`${CELL} break-words text-secondary`}>{fill.note ?? EMPTY_VALUE}</td>
    </tr>
  );
}

type FillTableProps = {
  fills: readonly TradeFill[];
  /** 成交的種類怎麼稱呼；沒有給時用回測的名稱。 */
  describeKind?: (code: string) => string;
};

/** 每一次成交：進場與每一次出場各自的價格、口數與手續費。參考價是沒有滑價時的價格。 */
export function FillTable({ fills, describeKind = describeFillKind }: FillTableProps) {
  if (fills.length === 0) {
    return <p className="text-muted">後端沒有回報這筆交易的任何成交。</p>;
  }
  return (
    <div className="overflow-x-auto">
      <table aria-label="成交" className="w-fit border-collapse">
        <thead>
          <tr className="text-small text-muted">
            {FILL_HEADERS.map((header) => (
              <th
                className={`${HEADER_CELL} whitespace-nowrap ${header.isFigure ? "text-right" : ""}`}
                key={header.label}
                scope="col"
              >
                {header.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {fills.map((fill, index) => (
            // 同一筆交易的成交依時間排列、不會重新排序；同一個時間可能有兩次成交，所以加上順序。
            <FillRow
              describeKind={describeKind}
              fill={fill}
              key={`${fill.time}-${fill.kind}-${index}`}
            />
          ))}
        </tbody>
      </table>
    </div>
  );
}

type FactsOrNoteProps = {
  facts: readonly Fact[];
  /** 清單是空的時候的說明。 */
  emptyNote: string;
};

export function FactsOrNote({ facts, emptyNote }: FactsOrNoteProps) {
  return facts.length === 0 ? <p className="text-muted">{emptyNote}</p> : <FactList facts={facts} />;
}

/** 進場當下的 Setup：交易計畫、每個條件是否成立，以及規則引擎記錄的成立依據。 */
export function SetupEvidence({ setup }: { setup: TradeSetup | null }) {
  if (setup === null) {
    return (
      <DetailSection heading="h4" title="進場當下的 Setup 依據">
        <p className="text-muted">後端沒有記錄這筆交易進場當下的 Setup 依據。</p>
      </DetailSection>
    );
  }
  return (
    <>
      <DetailSection heading="h4" title="進場當下的 Setup 依據">
        <FactList facts={listSetupFacts(setup)} />
      </DetailSection>
      <DetailSection heading="h4" title="條件 Conditions">
        <FactsOrNote emptyNote="沒有記錄任何條件。" facts={listConditionFacts(setup)} />
      </DetailSection>
      <DetailSection heading="h4" title="成立的依據 Evidence">
        <FactsOrNote emptyNote="沒有記錄成立的依據。" facts={listEvidenceFacts(setup)} />
      </DetailSection>
    </>
  );
}

/** 要另外向後端取得的部分：每一次成交，以及進場當下的 Setup。 */
function Execution({ detail }: { detail: BacktestTradeDetail }) {
  return (
    <>
      <DetailSection heading="h4" title="成交 Fills">
        <FillTable fills={detail.fills} />
      </DetailSection>
      <SetupEvidence setup={detail.setup} />
    </>
  );
}

type TradeDetailProps = {
  /** 這個區塊在頁面上的 id（展開按鈕的 `aria-controls`）。 */
  id: string;
  jobId: string;
  /** 這筆交易屬於哪一個策略。 */
  variant: string;
  trade: BacktestTrade;
};

/**
 * 一筆交易展開之後的內容。成本拆解、計畫、環境與模型分數來自表格裡的那一列，立刻顯示；
 * 每一次成交與進場當下的 Setup 另外向後端取得（`GET /backtests/{id}/trades/{sequence}`），
 * 取不到時只有那一段顯示錯誤，其他內容照常。
 */
export function TradeDetail({ id, jobId, variant, trade }: TradeDetailProps) {
  const query = useBacktestTrade(jobId, variant, trade.sequence);
  const view = toResourceView(query, "keep");

  return (
    <div className="flex flex-col gap-4 rounded-chip bg-ground p-4" id={id}>
      <DetailSection heading="h4" title="成本拆解 Costs">
        <FactList facts={listCostFacts(trade)} />
      </DetailSection>
      <DetailSection heading="h4" title="計畫與部位 Plan">
        <FactList facts={listPlanFacts(trade)} />
      </DetailSection>
      <DetailSection heading="h4" title="進場當下的環境 Context">
        <FactList facts={listContextFacts(trade)} />
      </DetailSection>
      <DetailSection heading="h4" title="模型分數 Scores">
        <FactsOrNote emptyNote="這筆交易沒有記錄模型分數。" facts={listScoreFacts(trade.scores)} />
      </DetailSection>
      {trade.notes.length > 0 && (
        <DetailSection heading="h4" title="備註 Notes">
          <ul className="flex list-disc flex-col gap-1 pl-5 text-small break-words text-secondary">
            {trade.notes.map((note) => (
              <li key={note}>{note}</li>
            ))}
          </ul>
        </DetailSection>
      )}
      {view.kind === "loading" && (
        <p className="text-muted" role="status">
          正在讀取這筆交易的成交與 Setup…
        </p>
      )}
      {view.kind === "error" && (
        <ErrorState
          error={view.error}
          lastSuccessAt={view.lastSuccessAt}
          onRetry={() => void query.refetch()}
          title="無法取得這筆交易的成交與 Setup"
        />
      )}
      {view.kind === "ready" && <Execution detail={view.data} />}
    </div>
  );
}
