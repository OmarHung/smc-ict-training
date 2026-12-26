import type { ReactNode } from "react";

import { LINK_CLASSES } from "./linkClasses";

export interface SectionLink {
  /** 網址上的錨點，整頁不可以重複。 */
  id: string;
  label: string;
}

type SectionNavProps = {
  /** 這一排連結的名稱，給輔助科技用。 */
  label: string;
  sections: readonly SectionLink[];
};

/** 很長的頁面：一排連結，點了直接跳到同一頁的那一塊。 */
export function SectionNav({ label, sections }: SectionNavProps) {
  return (
    <nav aria-label={label} className="flex flex-wrap items-center gap-x-5 gap-y-2">
      <span className="text-small text-muted">{label}</span>
      {sections.map(({ id, label: text }) => (
        <a className={LINK_CLASSES} href={`#${id}`} key={id}>
          {text}
        </a>
      ))}
    </nav>
  );
}

/** `SectionNav` 的連結會跳到的一塊。 */
export function Section({ id, children }: { id: string; children: ReactNode }) {
  return (
    <div className="flex min-w-0 scroll-mt-6 flex-col gap-gutter" id={id}>
      {children}
    </div>
  );
}
