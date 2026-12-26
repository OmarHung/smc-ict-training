import {
  BacktestIcon,
  CandlesIcon,
  DatabaseIcon,
  DatasetIcon,
  EvaluationIcon,
  KnowledgeIcon,
  MemoryIcon,
  ModelIcon,
  MonitoringIcon,
  ObservationIcon,
  OverviewIcon,
  PaperTradingIcon,
  ResearchIcon,
  ReviewIcon,
  StructureIcon,
} from "./icons";

/** 側邊欄的導覽設定。新增頁面時只需要改這個檔案。 */

export interface NavItem {
  href: string;
  label: string;
  Icon: typeof OverviewIcon;
}

export interface NavSection {
  /** 區段的標題；沒有標題的區段直接列出頁面。 */
  title: string | null;
  items: readonly NavItem[];
}

/** 目前已經實作的頁面，依區段分組。尚未實作的功能不在這裡，也不會有假的頁面。 */
export const NAV_SECTIONS: readonly NavSection[] = [
  {
    title: null,
    items: [
      { href: "/", label: "總覽 Overview", Icon: OverviewIcon },
      { href: "/monitoring", label: "監控 Monitoring", Icon: MonitoringIcon },
    ],
  },
  {
    title: "市場資料 Market Data",
    items: [
      { href: "/market", label: "資料收集 Collection", Icon: DatabaseIcon },
      { href: "/market/chart", label: "K 線圖 Chart", Icon: CandlesIcon },
    ],
  },
  {
    title: "規則引擎 Rule Engine",
    items: [{ href: "/analysis", label: "SMC / ICT 分析 Analysis", Icon: StructureIcon }],
  },
  {
    title: "訓練資料 Training Data",
    items: [{ href: "/datasets", label: "資料集 Datasets", Icon: DatasetIcon }],
  },
  {
    title: "模型訓練 Model Training",
    items: [{ href: "/training", label: "訓練與模型 Models", Icon: ModelIcon }],
  },
  {
    title: "研究 Research Lab",
    items: [{ href: "/research", label: "策略研究 Research", Icon: ResearchIcon }],
  },
  {
    title: "回測 Backtesting",
    items: [{ href: "/backtests", label: "回測與績效 Backtests", Icon: BacktestIcon }],
  },
  {
    title: "模擬交易 Paper Trading",
    items: [{ href: "/paper-trading", label: "模擬交易帳戶 Paper Trading", Icon: PaperTradingIcon }],
  },
  {
    title: "LLM 輔助 LLM Agents",
    items: [
      { href: "/agents/observations", label: "旁觀 Observations", Icon: ObservationIcon },
      { href: "/agents/reviews", label: "審查 Reviews", Icon: ReviewIcon },
      { href: "/agents/evaluations", label: "題庫評估 Evaluations", Icon: EvaluationIcon },
      { href: "/knowledge", label: "知識庫 Knowledge", Icon: KnowledgeIcon },
      { href: "/memory", label: "交易記憶 Memory", Icon: MemoryIcon },
    ],
  },
];

/** 所有導覽項目，不分區段。 */
export const NAV_ITEMS: readonly NavItem[] = NAV_SECTIONS.flatMap((section) => section.items);

/**
 * 模組 key（來自 `/api/v1/system/info`）對應的頁面路徑。
 * 某個模組的頁面實作完成之後才在這裡登記；沒有登記的模組在側邊欄只顯示狀態，不能點擊。
 */
export const MODULE_ROUTES: Readonly<Record<string, string>> = {
  market_data: "/market",
  smc_ict_rules: "/analysis",
  setup_dataset: "/datasets",
  ml_training: "/training",
  backtesting: "/backtests",
  paper_trading: "/paper-trading",
  continuous_learning: "/monitoring",
  llm_agents: "/agents/observations",
  research_lab: "/research",
};

const ROOT_PATH = "/";

/** 判斷導覽項目是否對應目前的路徑：首頁要完全相同，其他頁面包含子路徑。 */
export function isActivePath(pathname: string | null, href: string): boolean {
  if (pathname === null) {
    return false;
  }
  if (href === ROOT_PATH) {
    return pathname === ROOT_PATH;
  }
  return pathname === href || pathname.startsWith(`${href}/`);
}

/**
 * 目前路徑對應的導覽項目。同時符合多個項目時（`/market/chart` 也在 `/market` 底下）
 * 取路徑最長、也就是最具體的那一個，確保一次只有一個項目被標示為目前頁面。
 */
export function findActiveHref(pathname: string | null, hrefs: readonly string[]): string | null {
  const matches = hrefs.filter((href) => isActivePath(pathname, href));
  if (matches.length === 0) {
    return null;
  }
  return matches.reduce((best, href) => (href.length > best.length ? href : best));
}
