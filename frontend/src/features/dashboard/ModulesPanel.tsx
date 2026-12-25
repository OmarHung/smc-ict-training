import { Card } from "@/components/Card";
import { ErrorState } from "@/components/ErrorState";
import { Skeleton } from "@/components/Skeleton";
import { StaleNotice } from "@/components/StaleNotice";
import { StatusBadge } from "@/components/StatusBadge";
import { countAvailableModules, sortModulesByPhase } from "@/lib/modules";
import type { ResourceView } from "@/lib/resourceView";
import { MODULE_STATUS_PRESENTATION } from "@/lib/status";
import type { ModuleInfo, ModuleStatus, SystemInfo } from "@/types/system";

/** 載入中顯示一整列（桌面寬度是 4 欄）。 */
const SKELETON_CELL_COUNT = 4;

/**
 * 格線只畫在格子之間：每一格畫上邊與左邊，外層再往左上位移 1px 並裁切，
 * 這樣不論模組有幾個、每列有幾欄，最外圈都不會多出線。
 */
const GRID_CLASSES = "-mt-px -ml-px grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4";
const CELL_CLASSES = "flex flex-col gap-1.5 border-t border-l border-rule px-card py-4";

/** 已上線的模組名稱最亮，還沒上線的依序變暗。 */
const NAME_TONE: Record<ModuleStatus, string> = {
  available: "text-ink",
  in_progress: "text-secondary",
  planned: "text-muted",
};

function ModuleCell({ module }: { module: ModuleInfo }) {
  return (
    <li className={CELL_CLASSES}>
      <div className="flex items-center justify-between gap-3">
        <span className="text-small text-muted">Phase {module.phase}</span>
        <StatusBadge {...MODULE_STATUS_PRESENTATION[module.status]} />
      </div>
      <span className={`font-medium ${NAME_TONE[module.status]}`}>{module.name}</span>
    </li>
  );
}

function ModuleGridSkeleton() {
  return (
    <ul aria-hidden="true" className={GRID_CLASSES}>
      {Array.from({ length: SKELETON_CELL_COUNT }, (_, index) => (
        <li className={CELL_CLASSES} key={index}>
          <Skeleton className="h-5 w-16" />
          <Skeleton className="h-4 w-40" />
        </li>
      ))}
    </ul>
  );
}

function ModuleGrid({ modules }: { modules: readonly ModuleInfo[] }) {
  if (modules.length === 0) {
    return <p className="px-card pb-card text-muted">後端沒有回報任何模組。</p>;
  }
  return (
    <ol className={GRID_CLASSES}>
      {sortModulesByPhase(modules).map((module) => (
        <ModuleCell key={module.key} module={module} />
      ))}
    </ol>
  );
}

/** 標題列右側的進度，數字由模組清單算出來。 */
function AvailabilityCount({ modules }: { modules: readonly ModuleInfo[] }) {
  return (
    <p className="text-small whitespace-nowrap text-muted">
      <span className="figure text-ink">{countAvailableModules(modules)}</span> /{" "}
      <span className="figure">{modules.length}</span> 可用
    </p>
  );
}

type ModulesPanelProps = {
  view: ResourceView<SystemInfo>;
  onRetry: () => void;
  className?: string;
};

/** Modules / Roadmap：每個模組屬於哪個 phase、目前的實作狀態。 */
export function ModulesPanel({ view, onRetry, className }: ModulesPanelProps) {
  const modules = view.kind === "ready" ? view.data.modules : null;

  return (
    <Card
      aside={modules !== null && modules.length > 0 && <AvailabilityCount modules={modules} />}
      className={className}
      isBusy={view.kind === "loading"}
      title="模組路線圖 Roadmap"
    >
      {view.kind === "error" ? (
        <ErrorState
          error={view.error}
          lastSuccessAt={view.lastSuccessAt}
          onRetry={onRetry}
          title="無法取得模組清單"
        />
      ) : (
        <div className="overflow-hidden rounded-b-card">
          {modules === null ? <ModuleGridSkeleton /> : <ModuleGrid modules={modules} />}
        </div>
      )}
      {view.kind === "ready" && view.refreshError !== null && (
        <StaleNotice code={view.refreshError.code} />
      )}
    </Card>
  );
}
