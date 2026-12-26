"use client";

import {
  useEffect,
  useId,
  useRef,
  useState,
  type KeyboardEvent,
  type ReactNode,
  type Ref,
} from "react";

import { toApiError } from "@/services/apiError";

import { Button } from "./Button";
import { SubmitError } from "./SubmitError";

/** 確認流程走到哪裡；鍵盤焦點跟著它移動，不會因為按鈕消失而掉回頁面最上面。 */
type ConfirmStep = "idle" | "confirming" | "cancelled" | "sent";

type ConfirmationProps = {
  label: string;
  confirmLabel: string;
  cancelRef: Ref<HTMLButtonElement>;
  onConfirm: () => void;
  onCancel: () => void;
  children: ReactNode;
};

/** 再確認一次。留在頁面裡、不蓋住其他內容，所以不鎖住焦點；Escape 等同取消。 */
function Confirmation({
  label,
  confirmLabel,
  cancelRef,
  onConfirm,
  onCancel,
  children,
}: ConfirmationProps) {
  const messageId = useId();
  const cancelOnEscape = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key === "Escape") {
      onCancel();
    }
  };

  return (
    <div
      aria-describedby={messageId}
      aria-label={label}
      className="flex w-full flex-col items-start gap-3 rounded-chip border border-control p-3"
      onKeyDown={cancelOnEscape}
      role="alertdialog"
    >
      <div className="flex flex-col gap-2 text-secondary" id={messageId}>
        {children}
      </div>
      <div className="flex flex-wrap items-center gap-6">
        <Button onClick={onConfirm}>{confirmLabel}</Button>
        <Button onClick={onCancel} ref={cancelRef} variant="text">
          取消
        </Button>
      </div>
    </div>
  );
}

function useConfirmation() {
  const [step, setStep] = useState<ConfirmStep>("idle");
  const containerRef = useRef<HTMLDivElement>(null);
  const openRef = useRef<HTMLButtonElement>(null);
  const cancelRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (step === "confirming") {
      cancelRef.current?.focus();
    } else if (step === "cancelled") {
      openRef.current?.focus();
    } else if (step === "sent") {
      containerRef.current?.focus();
    }
  }, [step]);

  return { step, setStep, containerRef, openRef, cancelRef };
}

type ConfirmActionProps = {
  /** 按鈕的文字，也是確認區塊的名稱，例如「停止旁觀」。 */
  label: string;
  confirmLabel: string;
  isPending: boolean;
  /** 後端拒絕時的錯誤；沒有錯誤時是 null。 */
  error: Error | null;
  disabled?: boolean;
  /** 按下按鈕時先檢查（例如表單的欄位）；回傳 false 就不進入確認。 */
  canOpen?: () => boolean;
  onConfirm: () => void;
  /** 要確認的內容：會發生什麼事、會不會花錢、能不能還原。 */
  children: ReactNode;
};

/**
 * 要再確認一次才會送出的操作：會花錢的，或做了之後不能還原的。
 *
 * 焦點：確認區塊出現時移到「取消」（誤按 Enter 不會送出）；取消之後回到原本的按鈕；
 * 確定之後留在這個區塊上，後端回報的錯誤就顯示在這裡。
 */
export function ConfirmAction({
  label,
  confirmLabel,
  isPending,
  error,
  disabled = false,
  canOpen,
  onConfirm,
  children,
}: ConfirmActionProps) {
  const { step, setStep, containerRef, openRef, cancelRef } = useConfirmation();

  const open = () => {
    if (canOpen === undefined || canOpen()) {
      setStep("confirming");
    }
  };
  const confirm = () => {
    setStep("sent");
    onConfirm();
  };

  return (
    <div className="flex flex-col items-start gap-3 outline-none" ref={containerRef} tabIndex={-1}>
      {step === "confirming" ? (
        <Confirmation
          cancelRef={cancelRef}
          confirmLabel={confirmLabel}
          label={`確認${label}`}
          onCancel={() => setStep("cancelled")}
          onConfirm={confirm}
        >
          {children}
        </Confirmation>
      ) : (
        <Button disabled={disabled || isPending} onClick={open} ref={openRef}>
          {isPending ? "送出中…" : label}
        </Button>
      )}
      {error !== null && step !== "confirming" && (
        <SubmitError error={toApiError(error)} title={`${label}的請求失敗`} />
      )}
    </div>
  );
}
