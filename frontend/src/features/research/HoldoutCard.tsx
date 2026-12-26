"use client";

import { useState } from "react";

import { ConfirmAction } from "@/components/ConfirmAction";
import { Field } from "@/components/Field";
import { ResourceCard } from "@/components/ResourceCard";
import { StatusBadge } from "@/components/StatusBadge";
import { FailureNote } from "@/features/agents/cells";
import { useHoldoutRun, useOpenHoldout, useRetryHoldout } from "@/hooks/useResearch";
import { toResourceView } from "@/lib/resourceView";
import { SYNC_JOB_STATUS_PRESENTATION } from "@/lib/status";
import type { Experiment, HoldoutRun, ResearchCatalog } from "@/types/research";

import { describePattern, describeVariant } from "./researchLabels";
import { VariantResultItem } from "./VariantResults";

type SealedProps = {
  experiments: readonly Experiment[];
  catalog: ResearchCatalog | undefined;
};

/** 還沒有打開：選要送驗的實驗。 */
function SealedHoldout({ experiments, catalog }: SealedProps) {
  const mutation = useOpenHoldout();
  const [chosen, setChosen] = useState<readonly string[]>([]);
  const ready = experiments.filter((item) => (item.candidate_count ?? 0) > 0);
  const toggle = (id: string) =>
    setChosen((current) =>
      current.includes(id) ? current.filter((item) => item !== id) : [...current, id],
    );

  return (
    <div className="flex flex-col gap-4 px-card pb-card">
      <p className="text-secondary">
        還沒有打開。這是{catalog?.holdout.label ?? "一段從來沒有看過的行情"}
        ，用來確認通過的條件不是碰巧。
        <strong className="font-medium text-ink">只能打開一次</strong>
        ，建議先把想研究的都做完，再一起送驗。
      </p>
      {ready.length === 0 ? (
        <p className="text-muted">目前沒有通過的條件可以送驗。</p>
      ) : (
        <>
          <Field legend="要送驗的實驗">
            {ready.map((item) => (
              <label className="flex cursor-pointer items-start gap-2 text-secondary" key={item.id}>
                <input
                  checked={chosen.includes(item.id)}
                  className="mt-1"
                  onChange={() => toggle(item.id)}
                  type="checkbox"
                />
                <span className="figure min-w-0 break-words">
                  {item.name}（{item.candidate_count} 組）
                </span>
              </label>
            ))}
          </Field>
          <ConfirmAction
            confirmLabel="確定打開"
            disabled={chosen.length === 0}
            error={mutation.error}
            isPending={mutation.isPending}
            label="打開封存資料"
            onConfirm={() => mutation.mutate(chosen)}
          >
            <p>
              會用 {chosen.length} 個實驗裡通過的條件做最後的驗收。
              打開之後不能還原，之後找到的新條件也不能再用這段資料驗收。
            </p>
          </ConfirmAction>
        </>
      )}
    </div>
  );
}

function OpenedHoldout({
  run,
  catalog,
}: {
  run: HoldoutRun;
  catalog: ResearchCatalog | undefined;
}) {
  const retry = useRetryHoldout();
  return (
    <>
      <div className="flex flex-col items-start gap-3 px-card pb-card">
        <p className="text-secondary">
          已經打開過，不能再用來驗收新的條件。「成立」只代表命中率在另一段行情也比隨機好，不代表扣掉成本會賺錢。
        </p>
        {run.error_message !== null && <FailureNote message={run.error_message} />}
        {run.status === "failed" && (
          <ConfirmAction
            confirmLabel="確定重試"
            error={retry.error}
            isPending={retry.isPending}
            label="重跑驗收"
            onConfirm={() => retry.mutate()}
          >
            <p>送驗的條件不變，只是把沒有跑完的驗收跑完。</p>
          </ConfirmAction>
        )}
      </div>
      <ul aria-label="驗收結果">
        {run.candidates.map((item, index) => (
          <VariantResultItem
            key={`${item.experiment_id}-${index}`}
            result={run.results?.[index] ?? null}
            title={`${item.timeframe} ${describePattern(item.pattern, catalog)}：${describeVariant(item.conditions, catalog)}`}
          />
        ))}
      </ul>
    </>
  );
}

/** 封存資料：一段沒有看過的行情，只能用來驗收一次。 */
export function HoldoutCard(props: SealedProps) {
  const query = useHoldoutRun();
  // 「還沒打開」是 null，和載入中分開：包一層再交給卡片
  const view = toResourceView(query, "keep");
  return (
    <ResourceCard
      aside={(run) =>
        run === null ? (
          <StatusBadge label="封存中" tone="neutral" />
        ) : (
          <StatusBadge {...SYNC_JOB_STATUS_PRESENTATION[run.status]} />
        )
      }
      errorTitle="無法取得封存資料的狀態"
      onRetry={() => void query.refetch()}
      title="最後的驗收"
      view={view}
    >
      {(run) => {
        if (view.kind === "loading") {
          return <p className="px-card pb-card text-muted">正在讀取…</p>;
        }
        return run === null ? (
          <SealedHoldout {...props} />
        ) : (
          <OpenedHoldout catalog={props.catalog} run={run} />
        );
      }}
    </ResourceCard>
  );
}
