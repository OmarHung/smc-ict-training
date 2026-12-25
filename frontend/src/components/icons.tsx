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

export function AlertIcon({ className }: IconProps) {
  return (
    <IconFrame className={className}>
      <path d="M8 2.5l6 10.5H2z" />
      <path d="M8 6.5v3M8 11.25v.01" />
    </IconFrame>
  );
}
