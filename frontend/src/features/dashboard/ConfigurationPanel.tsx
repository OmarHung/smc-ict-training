import type { ReactNode } from "react";

import { Card } from "@/components/Card";
import { ErrorState } from "@/components/ErrorState";
import { Skeleton } from "@/components/Skeleton";
import { StaleNotice } from "@/components/StaleNotice";
import { EMPTY_VALUE } from "@/lib/format";
import type { ResourceView } from "@/lib/resourceView";
import type { SystemInfo } from "@/types/system";

type ConfigItemProps = {
  label: string;
  children: ReactNode;
};

function ConfigItem({ label, children }: ConfigItemProps) {
  return (
    <div className="flex flex-col gap-1.5 border-t border-rule px-card py-3 first:border-t-0 first:pt-0">
      <dt className="text-small text-muted">{label}</dt>
      <dd className="flex min-h-6 items-center">{children}</dd>
    </div>
  );
}

/** 一組代碼（標的、時間框架）。清單是空的就顯示破折號。 */
function CodeList({ codes }: { codes: readonly string[] }) {
  if (codes.length === 0) {
    return <span className="text-muted">{EMPTY_VALUE}</span>;
  }
  return (
    <ul className="flex flex-wrap gap-1.5">
      {codes.map((code) => (
        <li
          className="figure flex h-6 items-center rounded-chip bg-raised px-2 text-small whitespace-nowrap text-secondary"
          key={code}
        >
          {code}
        </li>
      ))}
    </ul>
  );
}

type ConfigurationListProps = {
  /** 還在載入時為 null：標籤照常顯示，值的位置放佔位色塊。 */
  info: SystemInfo | null;
};

function ConfigurationList({ info }: ConfigurationListProps) {
  return (
    <dl className="pb-2">
      <ConfigItem label="預設交易所">
        {info === null ? (
          <Skeleton className="h-4 w-16" />
        ) : (
          <span className="figure text-ink">{info.default_exchange}</span>
        )}
      </ConfigItem>
      <ConfigItem label="預設標的">
        {info === null ? (
          <Skeleton className="h-4 w-56" />
        ) : (
          <CodeList codes={info.default_symbols} />
        )}
      </ConfigItem>
      <ConfigItem label="預設時間框架">
        {info === null ? (
          <Skeleton className="h-4 w-48" />
        ) : (
          <CodeList codes={info.default_timeframes} />
        )}
      </ConfigItem>
    </dl>
  );
}

type ConfigurationPanelProps = {
  view: ResourceView<SystemInfo>;
  onRetry: () => void;
  className?: string;
};

/** Configuration：後端目前使用的預設交易所、標的與時間框架。 */
export function ConfigurationPanel({ view, onRetry, className }: ConfigurationPanelProps) {
  return (
    <Card className={className} isBusy={view.kind === "loading"} title="設定 Configuration">
      {view.kind === "error" ? (
        <ErrorState
          error={view.error}
          lastSuccessAt={view.lastSuccessAt}
          onRetry={onRetry}
          title="無法取得系統設定"
        />
      ) : (
        <ConfigurationList info={view.kind === "ready" ? view.data : null} />
      )}
      {view.kind === "ready" && view.refreshError !== null && (
        <StaleNotice code={view.refreshError.code} />
      )}
    </Card>
  );
}
