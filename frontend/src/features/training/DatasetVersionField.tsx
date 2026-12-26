import { Button } from "@/components/Button";
import { Field } from "@/components/Field";
import { SelectField } from "@/components/SelectField";
import { Skeleton } from "@/components/Skeleton";
import { formatCount } from "@/lib/format";
import type { ResourceView } from "@/lib/resourceView";
import type { DatasetVersion } from "@/types/dataset";

const LEGEND = "資料集版本";

/** 只有建好的版本才有樣本可以訓練。 */
function listUsableVersions(versions: readonly DatasetVersion[]): DatasetVersion[] {
  return versions.filter((version) => version.status === "succeeded");
}

function describeOption(version: DatasetVersion): string {
  return `${version.name} v${version.version} · ${formatCount(version.sample_count)} 筆樣本`;
}

type DatasetVersionFieldProps = {
  view: ResourceView<readonly DatasetVersion[]>;
  /** 選的版本（id）；還沒有選的時候是空字串。 */
  value: string;
  error?: string;
  onChange: (versionId: string) => void;
  onRetry: () => void;
};

/**
 * 選擇訓練用的資料集版本。清單完全來自 `/api/v1/datasets`，只列出建好的版本；
 * 取不到就說取不到，沒有建好的版本就說沒有，不提供寫死的選項。
 */
export function DatasetVersionField({
  view,
  value,
  error,
  onChange,
  onRetry,
}: DatasetVersionFieldProps) {
  if (view.kind === "loading") {
    return (
      <Field legend={LEGEND}>
        <Skeleton className="h-control w-full" />
      </Field>
    );
  }
  if (view.kind === "error") {
    return (
      <Field legend={LEGEND}>
        <p className="text-secondary" role="status">
          無法載入資料集版本 <span className="figure text-muted">({view.error.code})</span>
        </p>
        <div>
          <Button onClick={onRetry} variant="text">
            重試
          </Button>
        </div>
      </Field>
    );
  }
  const versions = listUsableVersions(view.data);
  if (versions.length === 0) {
    return (
      <Field error={error} legend={LEGEND}>
        <p className="text-muted">還沒有建好的資料集版本。請先到資料集頁建立一個。</p>
      </Field>
    );
  }

  return (
    <SelectField
      emptyLabel="請選擇"
      error={error}
      hint="只列出建好的版本。訓練只使用這個版本裡有成交的樣本。"
      label={LEGEND}
      onChange={onChange}
      options={versions.map((version) => ({ value: version.id, label: describeOption(version) }))}
      value={versions.some((version) => version.id === value) ? value : ""}
    />
  );
}
