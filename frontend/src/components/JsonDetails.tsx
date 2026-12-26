"use client";

import { useState } from "react";

type JsonDetailsProps = {
  title: string;
  value: unknown;
};

const INDENT = 2;

/** 收起來的原始 JSON。內容可能很大（例如整份行情快照），展開時才轉成文字。 */
export function JsonDetails({ title, value }: JsonDetailsProps) {
  const [isOpen, setIsOpen] = useState(false);

  return (
    <details onToggle={(event) => setIsOpen(event.currentTarget.open)}>
      <summary className="cursor-pointer text-small text-secondary hover:text-ink">{title}</summary>
      {isOpen && (
        <pre
          className="figure mt-2 max-h-96 overflow-auto rounded-chip bg-ground p-3 text-small text-secondary"
          tabIndex={0}
        >
          {JSON.stringify(value, null, INDENT)}
        </pre>
      )}
    </details>
  );
}
