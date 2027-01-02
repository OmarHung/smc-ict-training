"use client";

import { useEffect, useRef, useState } from "react";

import { Button } from "@/components/Button";
import { StatusBadge } from "@/components/StatusBadge";
import { SubmitError } from "@/components/SubmitError";
import { useActivateModel, useDeactivateModel } from "@/hooks/useModelActivation";
import { formatUtcDateTime } from "@/lib/format";
import { toApiError, type ApiError } from "@/services/apiError";
import type { GateCheck, Gates, ModelDetail } from "@/types/training";

import { describeModel, readGateChecks } from "./training";
import { describeGate, describeTask } from "./trainingLabels";

type Action = "activate" | "deactivate";

/** 兩個操作各自的文字。 */
const ACTION_TEXT: Readonly<
  Record<Action, { request: string; confirm: string; busy: string; failed: string; done: string }>
> = {
  activate: {
    request: "啟用這個模型",
    confirm: "確定啟用",
    busy: "啟用中…",
    failed: "啟用沒有成功",
    done: "已啟用",
  },
  deactivate: {
    request: "停用這個模型",
    confirm: "確定停用",
    busy: "停用中…",
    failed: "停用沒有成功",
    done: "已停用",
  },
};

function PassBadge({ passed }: { passed: boolean }) {
  return passed ? (
    <StatusBadge label="通過" tone="positive" />
  ) : (
    <StatusBadge label="未通過" tone="negative" />
  );
}

type CheckListProps = {
  label: string;
  checks: readonly GateCheck[];
};

/** 每一項檢查的結果與後端寫的說明。 */
export function CheckList({ label, checks }: CheckListProps) {
  return (
    <ul aria-label={label} className="flex flex-col gap-2">
      {checks.map((check) => (
        <li className="flex flex-wrap items-baseline gap-x-3 gap-y-1" key={check.name}>
          <PassBadge passed={check.passed} />
          <span className="text-ink">{describeGate(check.name)}</span>
          <span className="min-w-0 break-words text-secondary">{check.detail}</span>
        </li>
      ))}
    </ul>
  );
}

/** 這個模型現在是不是使用中，以及上一次啟用 / 停用的時間。 */
function CurrentState({ model }: { model: ModelDetail }) {
  if (model.is_active) {
    return (
      <p className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <StatusBadge label="使用中" tone="neutral" />
        {model.activated_at !== null && (
          <span className="figure text-small text-muted">
            啟用於 {formatUtcDateTime(model.activated_at)}
            {model.activated_by === null ? "" : ` · ${model.activated_by}`}
          </span>
        )}
      </p>
    );
  }
  return (
    <p className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
      <span className="text-secondary">未使用</span>
      {model.deactivated_at !== null && (
        <span className="figure text-small text-muted">
          上次停用於 {formatUtcDateTime(model.deactivated_at)}
        </span>
      )}
    </p>
  );
}

/** 啟用門檻的檢查：依目前的門檻與執行環境重新檢查的結果，啟用時後端以這個為準。 */
function GateSummary({ activation, registered }: { activation: Gates; registered: Gates }) {
  return (
    <div className="flex flex-col gap-2">
      <p className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <span className="text-small text-muted">啟用檢查（依目前的門檻與執行環境）</span>
        <PassBadge passed={activation.passed} />
        <span className="text-small text-muted">
          登錄當下：{registered.passed ? "通過" : "未通過"}
        </span>
      </p>
      {activation.checks.length === 0 ? (
        <p className="text-muted">後端沒有回報任何檢查項目。</p>
      ) : (
        <CheckList checks={activation.checks} label="啟用檢查" />
      )}
    </div>
  );
}

type RefusalProps = {
  action: Action;
  error: ApiError;
};

/** 後端拒絕時：原樣顯示錯誤，並列出每一項沒有通過的檢查與原因。 */
function Refusal({ action, error }: RefusalProps) {
  const failed = readGateChecks(error).filter((check) => !check.passed);

  return (
    <div className="flex flex-col gap-3">
      <SubmitError error={error} title={ACTION_TEXT[action].failed} />
      {failed.length > 0 && <CheckList checks={failed} label="沒有通過的檢查" />}
    </div>
  );
}

/** 啟用與停用：先按一次提出，再按一次確認才送出。 */
function useActivationControls(modelId: string) {
  const activate = useActivateModel();
  const deactivate = useDeactivateModel();
  const [confirming, setConfirming] = useState<Action | null>(null);
  const mutations = { activate, deactivate };
  const settled = (["activate", "deactivate"] as const).find(
    (action) => mutations[action].isError || mutations[action].isSuccess,
  );

  const request = (action: Action) => {
    activate.reset();
    deactivate.reset();
    setConfirming(action);
  };
  const confirm = (action: Action) => {
    setConfirming(null);
    mutations[action].mutate(modelId);
  };

  return {
    confirming,
    pending: activate.isPending ? "activate" : deactivate.isPending ? "deactivate" : null,
    /** 最近一次送出的操作與它的結果；還沒有送出過時為 null。 */
    result:
      settled === undefined
        ? null
        : { action: settled, error: mutations[settled].error, isSuccess: mutations[settled].isSuccess },
    request,
    confirm,
    cancel: () => setConfirming(null),
  } as const;
}

/** 確認的那一步要說清楚會發生什麼事。 */
function describeConfirmation(action: Action, model: ModelDetail): string {
  const name = describeModel(model);
  return action === "activate"
    ? `確定要啟用 ${name} 嗎？同一種模型（${describeTask(model.task)}）如果已經有使用中的，要先通過比較才能替換。`
    : `確定要停用 ${name} 嗎？停用之後，這一種模型（${describeTask(model.task)}）就沒有使用中的模型。`;
}

/**
 * 啟用 / 停用一個模型。後端每次啟用都重新檢查門檻：沒有通過就拒絕，
 * 這裡列出每一項沒有通過的檢查與原因。成功之後模型清單與明細會重新取得。
 */
/**
 * 確認區塊出現時把鍵盤焦點移過去（原本的按鈕已經不在畫面上，焦點會掉到頁面開頭），
 * 取消之後再把焦點還給原本的按鈕。焦點放在區塊本身而不是「確定」按鈕：連按兩次 Enter 不會直接送出。
 */
function useConfirmationFocus(isConfirming: boolean) {
  const confirmation = useRef<HTMLDivElement>(null);
  const request = useRef<HTMLDivElement>(null);
  const wasConfirming = useRef(false);

  useEffect(() => {
    if (isConfirming) {
      confirmation.current?.focus();
    } else if (wasConfirming.current) {
      request.current?.querySelector("button")?.focus();
    }
    wasConfirming.current = isConfirming;
  }, [isConfirming]);

  return [confirmation, request] as const;
}

export function ModelActivation({ model }: { model: ModelDetail }) {
  const controls = useActivationControls(model.id);
  const action: Action = model.is_active ? "deactivate" : "activate";
  const text = ACTION_TEXT[action];
  const { confirming, pending, result } = controls;
  const [confirmationRef, requestRef] = useConfirmationFocus(confirming !== null);

  return (
    <div className="flex min-w-0 flex-col gap-4">
      <CurrentState model={model} />
      <GateSummary activation={model.activation} registered={model.gates} />
      {confirming === null ? (
        <div ref={requestRef}>
          <Button disabled={pending !== null} onClick={() => controls.request(action)}>
            {pending === null ? text.request : ACTION_TEXT[pending].busy}
          </Button>
        </div>
      ) : (
        <div
          aria-label="確認"
          className="flex flex-col gap-3 focus:outline-none"
          ref={confirmationRef}
          role="group"
          tabIndex={-1}
        >
          <p className="text-ink">{describeConfirmation(confirming, model)}</p>
          <div className="flex flex-wrap items-center gap-4">
            <Button onClick={() => controls.confirm(confirming)}>
              {ACTION_TEXT[confirming].confirm}
            </Button>
            <Button onClick={controls.cancel} variant="text">
              取消
            </Button>
          </div>
        </div>
      )}
      {result !== null && result.error !== null && (
        <Refusal action={result.action} error={toApiError(result.error)} />
      )}
      {result !== null && result.isSuccess && (
        <p className="text-secondary" role="status">
          {ACTION_TEXT[result.action].done} <span className="figure">{describeModel(model)}</span>
          。模型清單與明細會重新向後端取得。
        </p>
      )}
    </div>
  );
}
