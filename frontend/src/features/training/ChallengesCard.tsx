"use client";

import { Button } from "@/components/Button";
import { ConfirmAction } from "@/components/ConfirmAction";
import { ResourceCard } from "@/components/ResourceCard";
import { StatusBadge } from "@/components/StatusBadge";
import { SubmitError } from "@/components/SubmitError";
import { FailureNote } from "@/features/agents/cells";
import {
  useChallenges,
  useRetrainModel,
  useRetryChallenge,
  useRollbackModel,
} from "@/hooks/useChallenges";
import { formatUtcMinute } from "@/lib/format";
import { toResourceView } from "@/lib/resourceView";
import { SYNC_JOB_STATUS_PRESENTATION, type StatusPresentation } from "@/lib/status";
import { toApiError } from "@/services/apiError";
import type { Challenge, ModelDetail } from "@/types/training";

import { CheckList } from "./ModelActivation";
import { describeModel } from "./training";

const STAGES: Readonly<Record<string, string>> = {
  building: "整理新行情",
  training: "重新訓練",
  comparing: "比較新舊模型",
};

const DAY_LENGTH = 10;

const isUnfinished = ({ status }: Challenge) => status === "pending" || status === "running";

function presentChallenge({ status, passed }: Challenge): StatusPresentation {
  if (passed === null) {
    return SYNC_JOB_STATUS_PRESENTATION[status];
  }
  return passed
    ? { label: "通過，可以替換", tone: "positive" }
    : { label: "沒有通過，不能替換", tone: "muted" };
}

function RetrainAction({ model }: { model: ModelDetail }) {
  const retrain = useRetrainModel();
  return (
    <ConfirmAction
      confirmLabel="確定重新訓練"
      error={retrain.error}
      isPending={retrain.isPending}
      label="用較新的行情重新訓練並比較"
      onConfirm={() => retrain.mutate(model.id)}
    >
      <p>
        沿用 {describeModel(model)} 的規則與訓練設定，只把行情延到最近，訓練出下一個版本。
        比較通過也不會自動替換。
      </p>
    </ConfirmAction>
  );
}

function RollbackAction({ model }: { model: ModelDetail }) {
  const rollback = useRollbackModel();
  const target = model.rollback_target;
  if (target === null) {
    return null;
  }
  return (
    <ConfirmAction
      confirmLabel="確定換回"
      error={rollback.error}
      isPending={rollback.isPending}
      label={`換回 ${describeModel(target)}`}
      onConfirm={() => rollback.mutate(model.id)}
    >
      <p>
        {describeModel(model)} 會停用，立刻換回 {describeModel(target)}。換回之後，這個版本不能再直接換上去。
      </p>
    </ConfirmAction>
  );
}

function ChallengeItem({ item }: { item: Challenge }) {
  const retry = useRetryChallenge();
  const challenger = item.challenger === null ? "重新訓練的模型" : describeModel(item.challenger);
  const stage = item.stage === null ? undefined : STAGES[item.stage];
  return (
    <li className="flex flex-col gap-3 border-t border-border px-card py-4">
      <div className="flex items-start justify-between gap-4">
        <div className="min-w-0">
          <h3 className="figure font-medium break-words text-ink">
            {challenger} 對 {item.champion === null ? "原本的模型" : describeModel(item.champion)}
          </h3>
          <p className="figure text-small text-muted">
            {formatUtcMinute(item.created_at)}
            {item.data_until !== null && ` · 行情到 ${item.data_until.slice(0, DAY_LENGTH)}`}
            {item.passed === null && stage !== undefined && ` · ${stage}`}
          </p>
        </div>
        <StatusBadge {...presentChallenge(item)} />
      </div>
      {item.error_message !== null && <FailureNote message={item.error_message} />}
      {item.report !== null && (
        <>
          <CheckList checks={item.report.checks} label="比較的檢查" />
          <p className="text-small text-muted">
            只看 {item.report.since.slice(0, DAY_LENGTH)} 之後的行情。這是原本的模型第{" "}
            {item.report.attempt} 次比較；比越多次，越容易碰巧通過一次。
          </p>
        </>
      )}
      {item.status === "failed" && (
        <div className="flex flex-col items-start gap-3">
          <Button disabled={retry.isPending} onClick={() => retry.mutate(item.id)}>
            {retry.isPending ? "送出中…" : "重新執行"}
          </Button>
          {retry.error !== null && (
            <SubmitError error={toApiError(retry.error)} title="沒有送出" />
          )}
        </div>
      )}
    </li>
  );
}

/** 替換與回復：用較新的行情重新訓練、看新舊模型的比較，以及把使用中的模型換回上一個。 */
export function ChallengesCard({ model }: { model: ModelDetail }) {
  const query = useChallenges(model.id);
  return (
    <ResourceCard
      errorTitle="無法取得模型的比較"
      onRetry={() => void query.refetch()}
      title="更新與替換"
      view={toResourceView(query, "keep")}
    >
      {(items) =>
        items === null ? (
          <p className="px-card pb-card text-muted">正在讀取…</p>
        ) : (
          <>
            <div className="flex flex-col gap-4 px-card pb-card">
              <p className="text-secondary">
                新模型要在兩個模型都沒看過的行情上比原本的準，才可以替換使用中的模型。
                通過只代表預測比較準，不代表可以獲利。
              </p>
              <div className="flex flex-wrap items-start gap-4">
                {!items.some(isUnfinished) && <RetrainAction model={model} />}
                <RollbackAction model={model} />
              </div>
            </div>
            {items.length === 0 ? (
              <p className="px-card pb-card text-muted">還沒有比較過。</p>
            ) : (
              <ul aria-label="模型的比較">
                {items.map((item) => (
                  <ChallengeItem item={item} key={item.id} />
                ))}
              </ul>
            )}
          </>
        )
      }
    </ResourceCard>
  );
}
