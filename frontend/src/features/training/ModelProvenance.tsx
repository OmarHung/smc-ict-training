import type { ReactNode } from "react";

import { DETAIL_GRID, DetailItem } from "@/components/DetailList";
import { EMPTY_VALUE, formatCount, formatUtcDateTime } from "@/lib/format";
import type { ModelDetail } from "@/types/training";

import { describeModel } from "./training";
import { formatFileSize } from "./trainingFormat";
import { describeAlgorithm, describeTask } from "./trainingLabels";

const SPEC_INDENT = 2;
const VERSION_SEPARATOR = " · ";

/** 這些版本號與雜湊是做什麼用的。 */
const PROVENANCE_NOTE =
  "同一個資料集版本（內容雜湊相同）、同一份設定（設定指紋相同）加上同樣的套件版本，才會訓練出同一個模型。模型檔的檢查碼用來確認檔案沒有被換過。";

function code(text: string): ReactNode {
  return <span className="figure break-all">{text}</span>;
}

function describeVersions(versions: Readonly<Record<string, string>>): string {
  const entries = Object.entries(versions);
  return entries.length === 0
    ? EMPTY_VALUE
    : entries.map(([name, version]) => `${name} ${version}`).join(VERSION_SEPARATOR);
}

/** 模型是用什麼資料、什麼設定訓練出來的。 */
function TrainingItems({ model }: { model: ModelDetail }) {
  return (
    <dl className={DETAIL_GRID}>
      <DetailItem label="模型編號">{code(model.id)}</DetailItem>
      <DetailItem label="種類與演算法">
        {describeTask(model.task)} · {describeAlgorithm(model.algorithm)}
      </DetailItem>
      <DetailItem label="資料集與版本">
        <span className="figure break-words">{describeModel(model.dataset)}</span>
      </DetailItem>
      <DetailItem label="資料集版本編號">{code(model.dataset.id)}</DetailItem>
      <DetailItem label="資料集內容雜湊 dataset_checksum">{code(model.dataset_checksum)}</DetailItem>
      <DetailItem label="資料集的模組版本 dataset_versions">
        <span className="figure break-words">{describeVersions(model.dataset_versions)}</span>
      </DetailItem>
      <DetailItem label="特徵版本 feature_version">{code(model.feature_version)}</DetailItem>
      <DetailItem label="特徵數">
        <span className="figure">{formatCount(model.feature_names.length)}</span>
      </DetailItem>
      <DetailItem label="訓練版本 training_version">{code(model.training_version)}</DetailItem>
      <DetailItem label="設定指紋 spec_fingerprint">{code(model.spec_fingerprint)}</DetailItem>
      <DetailItem label="訓練工作">{code(model.training_job_id)}</DetailItem>
      <DetailItem label="建立">
        <span className="figure">
          {formatUtcDateTime(model.created_at)} · {model.created_by}
        </span>
      </DetailItem>
    </dl>
  );
}

/** 實驗追蹤：有記錄到 MLflow 就顯示 run 的編號，沒有就顯示後端記下的原因。 */
function TrackingItem({ model }: { model: ModelDetail }) {
  if (model.mlflow_run_id !== null) {
    return <DetailItem label="MLflow run">{code(model.mlflow_run_id)}</DetailItem>;
  }
  return (
    <DetailItem label="MLflow run">
      <span className="text-warning">
        沒有記錄到 MLflow
        {model.tracking_error === null ? "" : `：${model.tracking_error}`}
      </span>
    </DetailItem>
  );
}

/** 訓練出來的模型檔與執行環境。 */
function ArtifactItems({ model }: { model: ModelDetail }) {
  return (
    <dl className={DETAIL_GRID}>
      <DetailItem label="模型檔檢查碼 artifact_checksum">{code(model.artifact_checksum)}</DetailItem>
      <DetailItem label="模型檔大小 artifact_size">
        <span className="figure">
          {formatFileSize(model.artifact_size)}（{formatCount(model.artifact_size)} bytes）
        </span>
      </DetailItem>
      <DetailItem label="套件版本 library_versions">
        <span className="figure break-words">{describeVersions(model.library_versions)}</span>
      </DetailItem>
      <TrackingItem model={model} />
    </dl>
  );
}

/** 同一段測試集被用來評估過幾個同類的模型；用得越多次，挑出來的那一個數字越樂觀。 */
function TestReuse({ reuse }: { reuse: ModelDetail["test_reuse"] }) {
  return (
    <div className="flex flex-col gap-1">
      <p className="text-secondary">
        這個資料集版本的測試集，已經用來評估過{" "}
        <span className="figure text-ink">{formatCount(reuse.count)}</span> 個同類的模型。
      </p>
      {reuse.note !== null && (
        <p className="rounded-chip bg-warning-bg px-3 py-2 break-words text-warning">{reuse.note}</p>
      )}
    </div>
  );
}

/**
 * 模型的來源：資料集與版本、內容雜湊、特徵版本、設定與指紋、套件版本、模型檔的檢查碼，
 * 以及測試集被重複使用的提醒。每一項都是後端記錄的值，原樣顯示。
 */
export function ModelProvenance({ model }: { model: ModelDetail }) {
  return (
    <div className="flex min-w-0 flex-col gap-4">
      <TrainingItems model={model} />
      <ArtifactItems model={model} />
      <p className="text-small text-muted">{PROVENANCE_NOTE}</p>
      <TestReuse reuse={model.test_reuse} />
      <details className="rounded-chip border border-rule">
        <summary className="cursor-pointer px-3 py-2 text-small text-secondary hover:text-ink">
          使用的特徵（{formatCount(model.feature_names.length)} 個）
        </summary>
        <ul aria-label="使用的特徵" className="figure flex flex-wrap gap-x-4 gap-y-1 px-3 pb-3 text-small text-secondary">
          {model.feature_names.map((name) => (
            <li key={name}>{name}</li>
          ))}
        </ul>
      </details>
      <pre
        aria-label="這個模型使用的完整設定"
        className="figure max-h-96 overflow-auto rounded-chip bg-ground p-3 text-small text-secondary"
        tabIndex={0}
      >
        {JSON.stringify(model.spec, null, SPEC_INDENT)}
      </pre>
    </div>
  );
}
