import Link from "next/link";

import { sortModulesByPhase } from "@/lib/modules";
import type { ResourceView } from "@/lib/resourceView";
import { MODULE_STATUS_PRESENTATION } from "@/lib/status";
import type { ModuleInfo } from "@/types/system";

import { MODULE_ROUTES } from "./navigation";
import { Skeleton } from "./Skeleton";

const SKELETON_ROW_COUNT = 4;
const ROW_CLASSES = "flex min-h-11 flex-col justify-center px-5 py-1";

/** 只有已上線、而且頁面已經登記的模組才有連結。 */
function resolveModuleRoute(module: ModuleInfo): string | undefined {
  return module.status === "available" ? MODULE_ROUTES[module.key] : undefined;
}

type ModuleRowProps = {
  module: ModuleInfo;
  onNavigate?: () => void;
};

function ModuleRow({ module, onNavigate }: ModuleRowProps) {
  const { label } = MODULE_STATUS_PRESENTATION[module.status];
  const route = resolveModuleRoute(module);
  // 尚未上線的模組用較暗的文字呈現，而且不是連結。
  const nameTone = module.status === "available" ? "text-secondary" : "text-muted";
  const content = (
    <>
      <span className={`truncate ${nameTone}`} title={module.name}>
        {module.name}
      </span>
      <span className="text-small text-muted">
        Phase {module.phase} · {label}
      </span>
    </>
  );

  if (route === undefined) {
    return <li className={ROW_CLASSES}>{content}</li>;
  }
  return (
    <li>
      <Link className={`${ROW_CLASSES} transition-colors hover:bg-raised`} href={route} onClick={onNavigate}>
        {content}
      </Link>
    </li>
  );
}

function ModuleListSkeleton() {
  return (
    <ul aria-hidden="true">
      {Array.from({ length: SKELETON_ROW_COUNT }, (_, index) => (
        <li className={`${ROW_CLASSES} gap-1.5`} key={index}>
          <Skeleton className="h-3 w-32" />
          <Skeleton className="h-3 w-20" />
        </li>
      ))}
    </ul>
  );
}

type SidebarModuleListProps = {
  view: ResourceView<readonly ModuleInfo[]>;
  onNavigate?: () => void;
};

/** 側邊欄的模組清單：內容完全來自 `/api/v1/system/info`，取不到就明說取不到。 */
export function SidebarModuleList({ view, onNavigate }: SidebarModuleListProps) {
  if (view.kind === "loading") {
    return <ModuleListSkeleton />;
  }
  if (view.kind === "error") {
    return (
      <p className="px-5 text-small text-muted" role="status">
        無法載入模組清單 <span className="figure">({view.error.code})</span>
      </p>
    );
  }
  if (view.data.length === 0) {
    return <p className="px-5 text-small text-muted">後端沒有回報任何模組。</p>;
  }
  return (
    <ul>
      {sortModulesByPhase(view.data).map((module) => (
        <ModuleRow key={module.key} module={module} onNavigate={onNavigate} />
      ))}
    </ul>
  );
}
