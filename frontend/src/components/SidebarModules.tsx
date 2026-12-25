"use client";

import { useSystemInfo } from "@/hooks/useSystemInfo";
import { toResourceView, type ResourceView } from "@/lib/resourceView";
import type { ModuleInfo, SystemInfo } from "@/types/system";

import { SidebarModuleList } from "./SidebarModuleList";

function selectModules(view: ResourceView<SystemInfo>): ResourceView<readonly ModuleInfo[]> {
  return view.kind === "ready" ? { ...view, data: view.data.modules } : view;
}

type SidebarModulesProps = {
  onNavigate?: () => void;
};

/** 訂閱 system info，把模組清單交給 SidebarModuleList 呈現。 */
export function SidebarModules({ onNavigate }: SidebarModulesProps) {
  const view = toResourceView(useSystemInfo(), "keep");

  return <SidebarModuleList onNavigate={onNavigate} view={selectModules(view)} />;
}
