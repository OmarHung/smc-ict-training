import { Card } from "@/components/Card";
import { DetailSection } from "@/components/DetailList";
import { FactList, type Fact } from "@/components/FactList";
import { StaleNotice } from "@/components/StaleNotice";
import { StatusBadge } from "@/components/StatusBadge";
import { WarningList } from "@/features/backtesting/HonestyNotices";
import { formatCount, shortRunId } from "@/lib/format";
import { PAPER_STATUS_PRESENTATION } from "@/lib/status";
import type { ApiError } from "@/services/apiError";
import type { PaperSessionDetail } from "@/types/paperTrading";

import { describeStopReason } from "./paperLabels";
import {
  describeAsOf,
  listProgressFacts,
  listStopFacts,
  resolveFreshness,
  type PaperFreshness,
} from "./paperSessions";
import { StopSessionButton } from "./StopSessionButton";

const LIST_SEPARATOR = "、";

type DetailProps = {
  detail: PaperSessionDetail;
};

/** 這是哪一個帳戶：名稱、編號、交易所、標的與撮合時間框架。 */
function listIdentityFacts(detail: PaperSessionDetail): Fact[] {
  return [
    { label: "名稱", value: detail.name },
    { label: "編號", value: shortRunId(detail.id) },
    { label: "模式 mode", value: detail.mode },
    { label: "交易所", value: detail.exchange },
    { label: "標的", value: detail.symbols.join(LIST_SEPARATOR) },
    { label: "撮合時間框架", value: detail.execution_timeframe },
  ];
}

/** 這個狀態代表什麼、接下來會發生什麼。失敗時說明原因，以及已經記錄的內容不會被改寫。 */
function StatusExplanation({ detail }: DetailProps) {
  switch (detail.status) {
    case "running":
      return (
        <p className="text-secondary">
          進行中：排程定期處理，新的 K 線收盤之後帳戶才會前進。
        </p>
      );
    case "stopping":
      return (
        <p className="text-warning" role="status">
          停止中：已經要求停止，下一次處理時會以最後一根的收盤價平倉、取消還沒成交的進場單，然後變成已停止。
        </p>
      );
    case "stopped":
      return (
        <p className="text-secondary">
          已停止
          {detail.stop_reason !== null && `（${describeStopReason(detail.stop_reason)}）`}
          ：帳戶的內容不會再改變。
        </p>
      );
    case "failed":
      return (
        <div className="flex flex-col gap-1 rounded-chip bg-negative-bg px-3 py-2" role="alert">
          <p className="font-medium text-negative">這個模擬交易不能繼續。</p>
          <p className="break-words text-ink">
            {detail.error_message ?? "後端沒有說明原因。"}
          </p>
          <p className="text-small text-secondary">
            已經記錄的內容保持原樣，不會被改寫；下面顯示的是失敗之前記錄下來的內容。
          </p>
        </div>
      );
  }
}

type FreshnessProps = DetailProps & {
  freshness: PaperFreshness | null;
};

/**
 * 帳戶處理到哪一刻、比取得資料時落後多少；落後很多時明顯標示。
 * 「取得資料時」用的是瀏覽器的時鐘（後端沒有回傳它自己的現在時間），所以明說是依這台電腦的時鐘。
 */
function FreshnessNote({ detail, freshness }: FreshnessProps) {
  return (
    <div className="flex flex-col gap-1">
      <p className="text-ink">
        <span className="text-muted">處理到 as_of：</span>
        <span className="figure">{describeAsOf(detail.as_of)}</span>
        {freshness !== null && (
          <span className="text-secondary">
            （取得資料時落後 {freshness.lag}，依這台電腦的時鐘）
          </span>
        )}
      </p>
      {freshness?.isStale === true && (
        <p className="flex flex-wrap items-center gap-x-3 gap-y-1 text-small text-warning" role="note">
          <StatusBadge label="落後" tone="warning" />
          帳戶的內容落後現在很多：下面的數字是 as_of 那一刻的樣子，不是現在的市場。
        </p>
      )}
    </div>
  );
}

/** 正在等哪一筆市場資料，以及最近一次處理遇到的問題（還在進行的帳戶）。 */
function ProcessingNotes({ detail }: DetailProps) {
  const hasTemporaryError = detail.error_message !== null && detail.status !== "failed";

  return (
    <>
      {detail.waiting_for !== null && (
        <p className="break-words text-secondary" role="note">
          <span className="text-muted">正在等待 waiting_for：</span>
          {detail.waiting_for}
        </p>
      )}
      {hasTemporaryError && (
        <div className="flex flex-col gap-1 rounded-chip bg-warning-bg px-3 py-2 text-warning" role="note">
          <p className="text-small font-medium">
            最近一次處理遇到問題（連續 {formatCount(detail.consecutive_failures)} 次沒有成功）
          </p>
          <p className="text-small break-words">{detail.error_message}</p>
        </div>
      )}
    </>
  );
}

type SessionStatusCardProps = DetailProps & {
  /** 這份內容是什麼時候從後端取得的（epoch 毫秒）。 */
  fetchedAt: number;
  /** 重新整理失敗、畫面上是先前的內容時的錯誤。 */
  refreshError: ApiError | null;
};

/**
 * 帳戶的狀態：是哪一個、進行到哪裡、為什麼停止或失敗、有沒有在等資料、後端對資料與模型的提醒，
 * 以及停止的按鈕（只有進行中的帳戶有）。
 */
export function SessionStatusCard({ detail, fetchedAt, refreshError }: SessionStatusCardProps) {
  const status = PAPER_STATUS_PRESENTATION[detail.status];
  const stopFacts = listStopFacts(detail);

  return (
    <Card aside={<StatusBadge label={status.label} tone={status.tone} />} title="帳戶狀態 Status">
      <div className="flex flex-col gap-4 px-card pb-card">
        <StatusExplanation detail={detail} />
        <FreshnessNote detail={detail} freshness={resolveFreshness(detail, fetchedAt)} />
        <ProcessingNotes detail={detail} />
        <WarningList title="市場資料與模型的提醒" warnings={detail.warnings} />
        <FactList facts={listIdentityFacts(detail)} />
        <DetailSection title="進度 Progress">
          <FactList facts={listProgressFacts(detail)} />
        </DetailSection>
        {stopFacts.length > 0 && (
          <DetailSection title="停止 Stop">
            <FactList facts={stopFacts} />
          </DetailSection>
        )}
        <StopSessionButton session={detail} />
      </div>
      {refreshError !== null && <StaleNotice code={refreshError.code} />}
    </Card>
  );
}
