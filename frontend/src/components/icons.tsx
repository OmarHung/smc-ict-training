import type { ReactNode } from "react";

/**
 * 介面用的線條圖示：統一 16px、1.5px 線寬、跟隨文字顏色。
 * 圖示都是裝飾性的（aria-hidden），語意由旁邊的文字或按鈕的 aria-label 提供。
 */

const ICON_SIZE = 16;

type IconProps = {
  className?: string;
};

type IconFrameProps = IconProps & {
  children: ReactNode;
};

function IconFrame({ className, children }: IconFrameProps) {
  return (
    <svg
      aria-hidden="true"
      className={className}
      fill="none"
      height={ICON_SIZE}
      stroke="currentColor"
      strokeLinecap="round"
      strokeLinejoin="round"
      strokeWidth={1.5}
      viewBox="0 0 16 16"
      width={ICON_SIZE}
    >
      {children}
    </svg>
  );
}

export function OverviewIcon({ className }: IconProps) {
  return (
    <IconFrame className={className}>
      <rect height="5" width="5" x="2" y="2" />
      <rect height="5" width="5" x="9" y="2" />
      <rect height="5" width="5" x="2" y="9" />
      <rect height="5" width="5" x="9" y="9" />
    </IconFrame>
  );
}

/** 資料收集：三層資料。 */
export function DatabaseIcon({ className }: IconProps) {
  return (
    <IconFrame className={className}>
      <ellipse cx="8" cy="4" rx="5" ry="2" />
      <path d="M3 4v8c0 1.1 2.2 2 5 2s5-.9 5-2V4" />
      <path d="M3 8c0 1.1 2.2 2 5 2s5-.9 5-2" />
    </IconFrame>
  );
}

/** K 線圖：兩根帶影線的 K 線。 */
export function CandlesIcon({ className }: IconProps) {
  return (
    <IconFrame className={className}>
      <path d="M5 2v2.5M5 10.5V13M11 3v2.5M11 11.5V14" />
      <rect height="6" width="3" x="3.5" y="4.5" />
      <rect height="6" width="3" x="9.5" y="5.5" />
    </IconFrame>
  );
}

/** 規則分析：高低點交替的市場結構，最後一段突破前高。 */
export function StructureIcon({ className }: IconProps) {
  return (
    <IconFrame className={className}>
      <path d="M2 12l3-5 3 3 5-7" />
      <path d="M10 3h3v3" />
      <path d="M2 14h12" />
    </IconFrame>
  );
}

/** 資料集：一列一筆樣本的表格，欄位是特徵與標籤。 */
export function DatasetIcon({ className }: IconProps) {
  return (
    <IconFrame className={className}>
      <rect height="11" width="12" x="2" y="2.5" />
      <path d="M2 6h12M2 9.5h12M6.5 6v7.5" />
    </IconFrame>
  );
}

/** 模型訓練：依特徵一層一層分開的決策樹。 */
export function ModelIcon({ className }: IconProps) {
  return (
    <IconFrame className={className}>
      <circle cx="8" cy="3.5" r="1.5" />
      <circle cx="4" cy="12.5" r="1.5" />
      <circle cx="12" cy="12.5" r="1.5" />
      <path d="M8 5v3M4 11V8h8v3" />
    </IconFrame>
  );
}

/** 回測：座標軸上一條有起伏的權益曲線。 */
export function BacktestIcon({ className }: IconProps) {
  return (
    <IconFrame className={className}>
      <path d="M2.5 2.5v11h11" />
      <path d="M5 10.5l2.5-3 2 1.5 3.5-4.5" />
    </IconFrame>
  );
}

/** 模擬交易：一張帳本，上面有幾筆紀錄。 */
export function PaperTradingIcon({ className }: IconProps) {
  return (
    <IconFrame className={className}>
      <path d="M4 2.5h8a1 1 0 0 1 1 1v9a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1v-9a1 1 0 0 1 1-1z" />
      <path d="M5.5 6h5M5.5 8.5h5M5.5 11h3" />
    </IconFrame>
  );
}

/** 旁觀：一隻眼睛。 */
export function ObservationIcon({ className }: IconProps) {
  return (
    <IconFrame className={className}>
      <path d="M1.5 8S4 3.5 8 3.5 14.5 8 14.5 8 12 12.5 8 12.5 1.5 8 1.5 8Z" />
      <circle cx="8" cy="8" r="2" />
    </IconFrame>
  );
}

/** 審查：放大鏡裡的勾。 */
export function ReviewIcon({ className }: IconProps) {
  return (
    <IconFrame className={className}>
      <circle cx="7" cy="7" r="4.5" />
      <path d="m10.5 10.5 3.5 3.5" />
      <path d="m5.2 7 1.3 1.3 2.3-2.6" />
    </IconFrame>
  );
}

/** 題庫評估：勾選的清單。 */
export function EvaluationIcon({ className }: IconProps) {
  return (
    <IconFrame className={className}>
      <path d="m2 4 1 1 2-2" />
      <path d="M7.5 4H14" />
      <path d="m2 11 1 1 2-2" />
      <path d="M7.5 11H14" />
    </IconFrame>
  );
}

/** 知識庫：打開的書。 */
export function KnowledgeIcon({ className }: IconProps) {
  return (
    <IconFrame className={className}>
      <path d="M8 4C6.5 3 4.5 2.5 2 2.5v10c2.5 0 4.5.5 6 1.5 1.5-1 3.5-1.5 6-1.5v-10C11.5 2.5 9.5 3 8 4Z" />
      <path d="M8 4v10" />
    </IconFrame>
  );
}

/** 交易記憶：往回走的時鐘。 */
export function MemoryIcon({ className }: IconProps) {
  return (
    <IconFrame className={className}>
      <path d="M2.5 8A5.5 5.5 0 1 0 4 4.2L2.5 5.5" />
      <path d="M2.5 2.5v3h3" />
      <path d="M8 5v3l2 1.5" />
    </IconFrame>
  );
}

export function MenuIcon({ className }: IconProps) {
  return (
    <IconFrame className={className}>
      <path d="M2 4.5h12M2 8h12M2 11.5h12" />
    </IconFrame>
  );
}

export function CloseIcon({ className }: IconProps) {
  return (
    <IconFrame className={className}>
      <path d="M3.5 3.5l9 9M12.5 3.5l-9 9" />
    </IconFrame>
  );
}

export function RefreshIcon({ className }: IconProps) {
  return (
    <IconFrame className={className}>
      <path d="M13.5 8a5.5 5.5 0 1 1-1.6-3.9" />
      <path d="M13.5 2.5v3h-3" />
    </IconFrame>
  );
}

export function LockIcon({ className }: IconProps) {
  return (
    <IconFrame className={className}>
      <rect height="6.5" width="9" x="3.5" y="7" />
      <path d="M5.5 7V5a2.5 2.5 0 0 1 5 0v2" />
    </IconFrame>
  );
}

/** 策略研究：燒瓶。 */
export function ResearchIcon({ className }: IconProps) {
  return (
    <IconFrame className={className}>
      <path d="M6 2h4M6.75 2v4L3 13.25h10L9.25 6V2M5 10h6" />
    </IconFrame>
  );
}

/** 監控：一條脈搏線。 */
export function MonitoringIcon({ className }: IconProps) {
  return (
    <IconFrame className={className}>
      <path d="M1.5 8.5h3l2-5 3 9 2-4h3" />
    </IconFrame>
  );
}

export function AlertIcon({ className }: IconProps) {
  return (
    <IconFrame className={className}>
      <path d="M8 2.5l6 10.5H2z" />
      <path d="M8 6.5v3M8 11.25v.01" />
    </IconFrame>
  );
}
