import type { ReactNode } from "react";
import Link from "next/link";

import type { ResourceView } from "@/lib/resourceView";
import { isNotFoundError } from "@/services/apiError";

import { Card } from "./Card";
import { ErrorState } from "./ErrorState";
import { LINK_CLASSES } from "./linkClasses";
import { PageHeader } from "./PageHeader";
import { RefreshButton } from "./RefreshButton";
import { StaleNotice } from "./StaleNotice";

type DetailPageProps<Data> = {
  /** 這一頁是什麼，例如「審查」；用在標題、載入中、找不到與錯誤的說明。 */
  noun: string;
  view: ResourceView<Data>;
  /** 有資料時的標題與說明。 */
  title: (data: Data) => string;
  summary: (data: Data) => string;
  backHref: string;
  backLabel: string;
  onRefresh: () => void;
  children: (data: Data) => ReactNode;
};

function describeView(view: ResourceView<unknown>, noun: string): string {
  if (view.kind === "loading") {
    return `正在讀取${noun}…`;
  }
  if (view.kind === "error") {
    return isNotFoundError(view.error) ? `找不到這份${noun}。` : `目前無法取得這份${noun}。`;
  }
  return "";
}

/** 可以直接用網址連到的明細頁：標題列與返回，以及載入中、找不到、取得失敗的呈現。 */
export function DetailPage<Data>({
  noun,
  view,
  title,
  summary,
  backHref,
  backLabel,
  onRefresh,
  children,
}: DetailPageProps<Data>) {
  const isReady = view.kind === "ready";

  return (
    <div className="flex flex-col gap-gutter">
      <PageHeader
        actions={
          <>
            <Link className={LINK_CLASSES} href={backHref}>
              {backLabel}
            </Link>
            <RefreshButton onClick={onRefresh} />
          </>
        }
        summary={isReady ? summary(view.data) : describeView(view, noun)}
        title={isReady ? title(view.data) : noun}
      />
      {view.kind === "error" && (
        <Card title={noun}>
          <ErrorState
            error={view.error}
            lastSuccessAt={view.lastSuccessAt}
            onRetry={onRefresh}
            title={describeView(view, noun)}
          />
        </Card>
      )}
      {isReady && view.refreshError !== null && <StaleNotice code={view.refreshError.code} />}
      {isReady && children(view.data)}
    </div>
  );
}
