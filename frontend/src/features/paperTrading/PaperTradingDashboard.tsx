"use client";

import { useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useQueryClient } from "@tanstack/react-query";

import { LINK_CLASSES } from "@/components/linkClasses";
import { PageHeader } from "@/components/PageHeader";
import { RefreshButton } from "@/components/RefreshButton";
import { SectionNav } from "@/components/SectionNav";
import { OBSERVATIONS_HREF, observationHref, observationStartHref } from "@/features/agents/routes";
import { useObservations } from "@/hooks/useAgents";
import { useMarketSymbols } from "@/hooks/useMarketData";
import { useModels } from "@/hooks/useModels";
import {
  hasActivePaperSessions,
  PAPER_QUERY_KEYS,
  resolvePaperPollInterval,
  usePaperOptions,
  usePaperSessions,
} from "@/hooks/usePaperTrading";
import { toResourceView } from "@/lib/resourceView";
import type { ModelQuery } from "@/types/training";

import { PAPER_SECTIONS, PaperAccount } from "./PaperAccount";
import { SimulationNotice } from "./PaperNotices";
import { describePaperSessions, resolveSelectedId } from "./paperSessions";
import { PaperSessionsPanel } from "./PaperSessionsPanel";
import { PaperStartForm } from "./PaperStartForm";

/** 可以選所有登錄過的模型；能不能用在某個策略由後端在開始時檢查。 */
const ALL_MODELS_QUERY: ModelQuery = {};

/** 這一頁讀的資料。重新整理失敗時繼續顯示先前的內容，並標示沒有更新。 */
function usePaperTradingPage() {
  const queryClient = useQueryClient();
  const linkedAccountId = useSearchParams().get("account") || null;
  const optionsQuery = usePaperOptions();
  // 輪詢的間隔跟著排程走：排程處理間隔的一半，不低於 10 秒；選項還沒有取得時用預設值。
  const pollIntervalMs = resolvePaperPollInterval(optionsQuery.data?.tick_interval_seconds);
  const sessionsQuery = usePaperSessions(pollIntervalMs);
  const symbolsQuery = useMarketSymbols();
  const modelsQuery = useModels(ALL_MODELS_QUERY);
  // 使用者選的帳戶；還沒有選（或選的那一個已經不在清單裡）時看最近的那一個。
  const [chosenId, setChosenId] = useState<string | null>(null);

  const sessions = toResourceView(sessionsQuery, "keep");
  const options = toResourceView(optionsQuery, "keep");
  const isActive = sessions.kind === "ready" && hasActivePaperSessions(sessions.data);
  const selectedId =
    sessions.kind === "ready"
      ? (chosenId === null ? linkedAccountId : null) ?? resolveSelectedId(sessions.data, chosenId)
      : null;

  return {
    sessions,
    options,
    symbols: toResourceView(symbolsQuery, "keep"),
    models: toResourceView(modelsQuery, "keep"),
    pollIntervalMs,
    selectedId,
    selectedAccount:
      sessions.kind === "ready" ? sessions.data.find(({ id }) => id === selectedId) : undefined,
    liveTradingEnabled: options.kind === "ready" ? options.data.live_trading_enabled : null,
    /** 清單裡有進行中的帳戶，而且輪詢正常運作。 */
    isPolling: isActive && sessions.kind === "ready" && sessions.refreshError === null,
    select: setChosenId,
    retrySessions: () => void sessionsQuery.refetch(),
    retryOptions: () => void optionsQuery.refetch(),
    retrySymbols: () => void symbolsQuery.refetch(),
    retryModels: () => void modelsQuery.refetch(),
    refreshAll: () => {
      void queryClient.invalidateQueries({ queryKey: PAPER_QUERY_KEYS.all });
      void symbolsQuery.refetch();
      void modelsQuery.refetch();
    },
  };
}

/**
 * 模擬交易頁的資料來源與版面。
 *
 * 這一頁要回答的問題是「模擬的帳戶現在是什麼樣子、它為什麼進場或沒有進場、扣掉成本之後的結果如何」：
 * 最上面是一律看得到的聲明（成交全部是模擬的、系統沒有實盤下單功能），接著是帳戶清單與開始模擬交易的表單，
 * 下面是選定帳戶的完整內容。畫面上的每個值都來自後端 API；取不到時各區塊顯示自己的錯誤狀態，
 * 還沒有資料就說還沒有資料，不填入任何預設值或示範用的數字。
 */
export function PaperTradingDashboard() {
  const page = usePaperTradingPage();
  const observations = useObservations();
  const watching = observations.data?.find(
    (record) => record.status === "observing" && record.account_id === page.selectedId,
  );
  const observationAction = watching
    ? { href: observationHref(watching.id), label: "查看這個帳戶的 AI 旁觀" }
    : observations.isSuccess && page.selectedAccount
      ? { href: observationStartHref(page.selectedAccount.id), label: "設定這個帳戶的 AI 旁觀" }
      : { href: OBSERVATIONS_HREF, label: "開啟 AI 旁觀" };

  return (
    <div className="flex flex-col gap-gutter">
      <PageHeader
        actions={<RefreshButton onClick={page.refreshAll} />}
        summary={describePaperSessions(page.sessions)}
        title="模擬交易 Paper Trading"
      />
      <SimulationNotice liveTradingEnabled={page.liveTradingEnabled} />
      {page.selectedAccount?.status === "running" && (
        <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-2 rounded-card bg-surface px-card py-3">
          <p className="min-w-0 break-words text-secondary">
            <span className="font-medium text-ink">{page.selectedAccount.name}</span>{" "}
            {watching ? "已有 AI 旁觀。" : "可由 AI 記錄新訊號的判斷。"}
          </p>
          <div className="flex flex-wrap gap-x-4 gap-y-2">
            <Link className={LINK_CLASSES} href={observationAction.href}>
              {observationAction.label}
            </Link>
            <a className={LINK_CLASSES} href="#paper-status">
              跳到帳戶狀態
            </a>
          </div>
        </div>
      )}
      {/* 與其他頁面相同的 12 欄格線：帳戶清單 8 欄、表單 4 欄。 */}
      <div className="grid grid-cols-1 items-start gap-gutter xl:grid-cols-12">
        <div className="flex min-w-0 flex-col gap-gutter xl:col-span-8">
          <PaperSessionsPanel
            isPolling={page.isPolling}
            onRetry={page.retrySessions}
            onSelect={page.select}
            selectedId={page.selectedId}
            view={page.sessions}
          />
          {/* 帳戶的內容排在很長的表單下面，從這裡可以直接跳過去。 */}
          {page.selectedId !== null && (
            <SectionNav label="檢視中的帳戶" sections={PAPER_SECTIONS} />
          )}
        </div>
        <PaperStartForm
          className="xl:col-span-4"
          modelsView={page.models}
          onRetryModels={page.retryModels}
          onRetryOptions={page.retryOptions}
          onRetrySymbols={page.retrySymbols}
          onStarted={page.select}
          optionsView={page.options}
          symbolsView={page.symbols}
        />
      </div>
      {page.selectedId !== null && (
        // 換帳戶時整個重來：頁數、篩選條件與展開的列都不帶到另一個帳戶。
        <PaperAccount
          key={page.selectedId}
          pollIntervalMs={page.pollIntervalMs}
          sessionId={page.selectedId}
        />
      )}
    </div>
  );
}
