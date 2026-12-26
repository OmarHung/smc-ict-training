import { Button } from "@/components/Button";
import { formatUtcDateTime } from "@/lib/format";
import type { ResourceView } from "@/lib/resourceView";
import type { Model } from "@/types/training";

import { describeModel, listActiveModels, type ActiveModelSlot } from "./training";
import { describeTask } from "./trainingLabels";

const HEADING = "使用中的模型 Active";

type SlotProps = {
  slot: ActiveModelSlot;
  onSelect: (modelId: string) => void;
};

/** 一種模型目前使用中的是哪一個、什麼時候啟用的；沒有就直接說沒有。 */
function ActiveSlot({ slot, onSelect }: SlotProps) {
  const { task, model } = slot;

  return (
    <li className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
      <span className="text-muted">{describeTask(task)}</span>
      {model === null ? (
        <span className="text-secondary">沒有使用中的模型</span>
      ) : (
        <>
          <span className="figure text-ink">{describeModel(model)}</span>
          {model.activated_at !== null && (
            <span className="figure text-small text-muted">
              啟用於 {formatUtcDateTime(model.activated_at)}
            </span>
          )}
          <Button onClick={() => onSelect(model.id)} variant="text">
            檢視
          </Button>
        </>
      )}
    </li>
  );
}

type ActiveModelsProps = {
  /** 使用中的模型（`GET /models?is_active=true`），與下方清單的篩選條件無關。 */
  view: ResourceView<readonly Model[]>;
  onSelect: (modelId: string) => void;
  onRetry: () => void;
};

/**
 * 每一種模型目前使用中的是哪一個。同一種模型同時最多只有一個使用中；
 * 這份資料另外向後端查詢，所以不受下方清單的篩選與筆數上限影響。
 */
export function ActiveModels({ view, onSelect, onRetry }: ActiveModelsProps) {
  return (
    <div className="flex flex-col gap-2 px-card pb-4">
      <h3 className="text-small font-medium text-ink">{HEADING}</h3>
      {view.kind === "loading" && (
        <p className="text-muted" role="status">
          正在讀取使用中的模型…
        </p>
      )}
      {view.kind === "error" && (
        <div className="flex flex-wrap items-baseline gap-x-3">
          <p className="text-secondary" role="status">
            無法取得使用中的模型 <span className="figure text-muted">({view.error.code})</span>
          </p>
          <Button onClick={onRetry} variant="text">
            重試
          </Button>
        </div>
      )}
      {view.kind === "ready" && (
        <ul aria-label="使用中的模型" className="flex flex-col gap-1">
          {listActiveModels(view.data).map((slot) => (
            <ActiveSlot key={slot.task} onSelect={onSelect} slot={slot} />
          ))}
        </ul>
      )}
      {view.kind === "ready" && view.refreshError !== null && (
        <p className="text-small text-warning" role="status">
          無法更新使用中的模型，顯示的是先前取得的資料{" "}
          <span className="figure">({view.refreshError.code})</span>
        </p>
      )}
    </div>
  );
}
