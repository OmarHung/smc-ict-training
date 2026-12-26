"use client";

import { DetailSection } from "@/components/DetailList";
import { ErrorState } from "@/components/ErrorState";
import { FactList } from "@/components/FactList";
import { FactsOrNote, FillTable } from "@/features/backtesting/TradeDetail";
import { listContextFacts, listCostFacts, listScoreFacts } from "@/features/backtesting/tradeFacts";
import { usePaperTrade } from "@/hooks/usePaperTrading";
import { toResourceView } from "@/lib/resourceView";
import type { PaperTrade, PaperTradeDetail as PaperTradeDetailData } from "@/types/paperTrading";

import { describeTransactionKind } from "./paperLabels";
import { listPaperPlanFacts } from "./paperTradeFacts";
import { SignalEvidence } from "./SignalEvidence";

/** 要另外向後端取得的部分：每一次成交，以及進場當下的 Setup 與決策。 */
function Execution({ detail }: { detail: PaperTradeDetailData }) {
  return (
    <>
      <DetailSection heading="h4" title="成交 Fills">
        <FillTable describeKind={describeTransactionKind} fills={detail.fills} />
      </DetailSection>
      {detail.signal === null ? (
        <DetailSection heading="h4" title="進場當下的 Setup 與決策">
          <p className="text-muted">後端沒有記錄這筆交易進場當下的 Setup 與決策。</p>
        </DetailSection>
      ) : (
        <SignalEvidence signal={detail.signal} />
      )}
    </>
  );
}

type PaperTradeDetailProps = {
  /** 這個區塊在頁面上的 id（展開按鈕的 `aria-controls`）。 */
  id: string;
  sessionId: string;
  trade: PaperTrade;
};

/**
 * 一筆模擬交易展開之後的內容。成本拆解、計畫、環境與模型分數來自表格裡的那一列，立刻顯示；
 * 每一次成交與進場當下的 Setup、每一項檢查另外向後端取得（`GET /paper-trading/trades/{sequence}`），
 * 取不到時只有那一段顯示錯誤，其他內容照常。
 */
export function PaperTradeDetail({ id, sessionId, trade }: PaperTradeDetailProps) {
  const query = usePaperTrade(sessionId, trade.sequence);
  const view = toResourceView(query, "keep");

  return (
    <div className="flex flex-col gap-4 rounded-chip bg-ground p-4" id={id}>
      <DetailSection heading="h4" title="成本拆解 Costs">
        <FactList facts={listCostFacts(trade)} />
      </DetailSection>
      <DetailSection heading="h4" title="計畫與部位 Plan">
        <FactList facts={listPaperPlanFacts(trade)} />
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
