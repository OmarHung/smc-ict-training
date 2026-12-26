import { Card } from "@/components/Card";
import { DataTable, type DataTableColumn } from "@/components/DataTable";
import { DetailSection } from "@/components/DetailList";
import { FactList } from "@/components/FactList";
import { StatusBadge } from "@/components/StatusBadge";
import { COSTS_INCLUDED_NOTE } from "@/features/backtesting/backtests";
import type { PaperExposure, PaperRiskState, PaperSessionDetail } from "@/types/paperTrading";

import {
  listBalanceFacts,
  listExposureFacts,
  listExposureRows,
  listMarginFacts,
  listRiskStateFacts,
  resolveRiskBlock,
  type ExposureRow,
} from "./accountFacts";
import { figureCell, labelCell } from "./ledgerCells";
import { AsOfNote, NoDataYet } from "./PaperNotices";

const TITLE = "帳戶總覽 Account";

const EXPOSURE_COLUMNS: readonly DataTableColumn<ExposureRow>[] = [
  { id: "symbol", header: "標的", render: (row) => figureCell(row.symbol) },
  { id: "direction", header: "方向", render: (row) => labelCell(row.direction) },
  { id: "kind", header: "持倉 / 掛單", render: (row) => labelCell(row.kind) },
  { id: "notional", header: "名目金額", align: "right", render: (row) => figureCell(row.notional) },
  { id: "risk", header: "打到停損的虧損", align: "right", render: (row) => figureCell(row.risk) },
];

/** 曝險：總計，以及每一個部位與掛單各自的名目金額與風險。快照沒有這一段時說沒有資料。 */
function ExposureSection({ exposure }: { exposure: PaperExposure | null }) {
  if (exposure === null) {
    return (
      <DetailSection className="px-card" title="曝險 Risk Exposure">
        <p className="text-muted">帳戶快照沒有曝險的內容（沒有資料）。</p>
      </DetailSection>
    );
  }
  return (
    <div className="flex min-w-0 flex-col gap-3">
      <DetailSection className="px-card" title="曝險 Risk Exposure">
        <FactList facts={listExposureFacts(exposure)} />
      </DetailSection>
      <DataTable
        columns={EXPOSURE_COLUMNS}
        emptyMessage="目前沒有任何部位或掛單，沒有曝險。"
        getRowKey={(row) => row.key}
        label="曝險明細"
        minWidthClass="min-w-120"
        rows={listExposureRows(exposure)}
        skeletonRowCount={0}
      />
    </div>
  );
}

/** 風險狀態：回撤、當日虧損、連續虧損；風險限制擋住新部位時明確標示是哪一條。 */
function RiskSection({ risk }: { risk: PaperRiskState | null }) {
  const block = resolveRiskBlock(risk);

  return (
    <DetailSection className="px-card" title="風險狀態 Risk">
      {block !== null && (
        <div className="flex flex-col gap-1 rounded-chip bg-warning-bg px-3 py-2 text-warning" role="note">
          <p className="flex flex-wrap items-center gap-x-3 gap-y-1 text-small font-medium">
            <StatusBadge label="風險限制成立" tone="warning" />
            目前不開新部位：{block.label}
          </p>
          {block.detail !== null && <p className="text-small break-words">{block.detail}</p>}
        </div>
      )}
      {risk === null ? (
        <p className="text-muted">帳戶快照沒有風險狀態的內容（沒有資料）。</p>
      ) : (
        <FactList facts={listRiskStateFacts(risk)} />
      )}
    </DetailSection>
  );
}

/**
 * 帳戶總覽：餘額、權益、已實現與未實現損益、當日損益、報酬率、保證金、曝險與風險狀態。
 * 內容是帳戶在 `as_of` 那一刻的快照（已扣除交易成本），不是即時報價；
 * 還沒處理過任何一根 K 線時沒有快照，直接說還沒有資料，不顯示 0。損益的數字不用獲利或虧損的顏色。
 */
export function AccountOverview({ detail }: { detail: PaperSessionDetail }) {
  const { snapshot } = detail;

  if (snapshot === null) {
    return (
      <Card title={TITLE}>
        <NoDataYet>
          這個帳戶還沒處理過任何一根 K 線，第一根撮合 K 線收盤之後才會有餘額、權益與損益。
        </NoDataYet>
      </Card>
    );
  }
  return (
    <Card title={TITLE}>
      <div className="flex flex-col gap-5 pb-card">
        <div className="flex flex-col gap-1 px-card">
          <AsOfNote asOf={snapshot.as_of ?? detail.as_of} />
          <p className="text-small text-secondary" role="note">
            所有金額{COSTS_INCLUDED_NOTE}；成交全部是模擬的。
          </p>
        </div>
        <DetailSection className="px-card" title="餘額與損益 Balance & PnL">
          <FactList facts={listBalanceFacts(snapshot)} />
        </DetailSection>
        <DetailSection className="px-card" title="保證金與筆數 Margin & Counts">
          <FactList facts={listMarginFacts(snapshot)} />
        </DetailSection>
        <ExposureSection exposure={snapshot.exposure} />
        <RiskSection risk={snapshot.risk} />
      </div>
    </Card>
  );
}
