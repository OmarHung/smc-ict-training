"use client";

import { useEffect, useId, useRef, useState, type KeyboardEvent, type Ref } from "react";

import { Button } from "@/components/Button";
import { SubmitError } from "@/components/SubmitError";
import { useStopPaperTrading } from "@/hooks/useStopPaperTrading";
import { toApiError } from "@/services/apiError";
import type { PaperSession } from "@/types/paperTrading";

import { canStopSession } from "./paperSessions";

/**
 * 確認流程走到哪裡。按鈕換成確認區塊（或換回來）時，原本有焦點的按鈕已經不在頁面上，
 * 所以鍵盤焦點跟著這個狀態移動，不會掉回頁面最上面。
 */
type ConfirmStep = "idle" | "confirming" | "cancelled" | "sent";

type StopConfirmationProps = {
  sessionName: string;
  /** 「取消」按鈕：確認區塊出現時焦點移到這裡。 */
  cancelRef: Ref<HTMLButtonElement>;
  onConfirm: () => void;
  onCancel: () => void;
};

/**
 * 再確認一次。用 alertdialog 並指出說明文字：焦點移進來時，輔助科技會把要確認的內容讀出來。
 * 這個區塊留在頁面裡、不蓋住其他內容，所以不鎖住焦點；Escape 等同取消。
 */
function StopConfirmation({ sessionName, cancelRef, onConfirm, onCancel }: StopConfirmationProps) {
  const messageId = useId();
  const cancelOnEscape = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key === "Escape") {
      onCancel();
    }
  };

  return (
    <div
      aria-describedby={messageId}
      aria-label="確認停止模擬交易"
      className="flex flex-col items-start gap-2"
      onKeyDown={cancelOnEscape}
      role="alertdialog"
    >
      <p className="text-secondary" id={messageId}>
        確定要停止 <span className="figure text-ink">{sessionName}</span>
        ？下一次處理時會以最後一根的收盤價平倉、取消還沒成交的進場單；停止之後不能再繼續。
      </p>
      <div className="flex flex-wrap items-center gap-6">
        <Button onClick={onConfirm}>確定停止</Button>
        <Button onClick={onCancel} ref={cancelRef} variant="text">
          取消
        </Button>
      </div>
    </div>
  );
}

/** 確認流程走到哪裡，以及跟著它移動的鍵盤焦點。 */
function useStopConfirmation() {
  const [step, setStep] = useState<ConfirmStep>("idle");
  const containerRef = useRef<HTMLDivElement>(null);
  const stopRef = useRef<HTMLButtonElement>(null);
  const cancelRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (step === "confirming") {
      cancelRef.current?.focus();
    } else if (step === "cancelled") {
      stopRef.current?.focus();
    } else if (step === "sent") {
      containerRef.current?.focus();
    }
  }, [step]);

  return { step, setStep, containerRef, stopRef, cancelRef };
}

type StopSessionButtonProps = {
  session: Pick<PaperSession, "id" | "name" | "status">;
};

/**
 * 停止模擬交易。只有進行中的帳戶看得到按鈕；按下之後要再確認一次才會送出，因為停止之後不能再繼續。
 * 後端接受之後帳戶先變成「停止中」，下一次處理時才平倉；被拒絕時原樣顯示後端回報的錯誤。
 *
 * 鍵盤焦點：確認區塊出現時移到「取消」（誤按 Enter 不會停止）；取消之後回到「停止模擬交易」；
 * 確定之後留在這個區塊上，結果（已接受或錯誤）就顯示在這裡。
 */
export function StopSessionButton({ session }: StopSessionButtonProps) {
  const { step, setStep, containerRef, stopRef, cancelRef } = useStopConfirmation();
  const mutation = useStopPaperTrading();
  const canStop = canStopSession(session);
  const isConfirming = step === "confirming";

  const confirm = () => {
    setStep("sent");
    mutation.mutate(session.id);
  };

  return (
    <div className="flex flex-col items-start gap-3 outline-none" ref={containerRef} tabIndex={-1}>
      {canStop && !isConfirming && (
        <Button disabled={mutation.isPending} onClick={() => setStep("confirming")} ref={stopRef}>
          {mutation.isPending ? "送出中…" : "停止模擬交易"}
        </Button>
      )}
      {canStop && isConfirming && (
        <StopConfirmation
          cancelRef={cancelRef}
          onCancel={() => setStep("cancelled")}
          onConfirm={confirm}
          sessionName={session.name}
        />
      )}
      {mutation.isError && (
        <SubmitError error={toApiError(mutation.error)} title="停止模擬交易的請求失敗" />
      )}
      {mutation.isSuccess && (
        <p className="text-secondary" role="status">
          後端已經接受停止的要求。
          {!mutation.data.meta.dispatched &&
            "沒有成功通知背景工作立刻處理，排程下一次執行時才會平倉。"}
        </p>
      )}
    </div>
  );
}
