"use client";

import { useState } from "react";

import type { TranscriptEntry } from "@/types/agents";

const SPEAKER_LABELS: Readonly<Record<string, string>> = {
  controller: "系統",
  agent: "Agent",
};

function Entry({ entry }: { entry: TranscriptEntry }) {
  const speaker = entry.from ?? "";
  return (
    <li className="flex flex-col gap-1">
      <p className="text-small text-muted">{SPEAKER_LABELS[speaker] ?? speaker}</p>
      {entry.text !== null && entry.text !== "" && (
        <p className="figure max-h-96 overflow-auto rounded-chip bg-ground p-3 text-small break-words whitespace-pre-wrap text-secondary">
          {entry.text}
        </p>
      )}
      {entry.tool_calls.length > 0 && (
        <p className="figure text-small break-words text-muted">
          使用工具：{entry.tool_calls.join("、")}
        </p>
      )}
    </li>
  );
}

/** 可見的對話，預設收起來；展開才產生內容。後端不保存模型的私有推理，這裡也不會有。 */
export function TranscriptView({ entries }: { entries: readonly TranscriptEntry[] }) {
  const [isOpen, setIsOpen] = useState(false);
  if (entries.length === 0) {
    return null;
  }
  return (
    <details onToggle={(event) => setIsOpen(event.currentTarget.open)}>
      <summary className="cursor-pointer text-small text-secondary hover:text-ink">
        可見的對話（{entries.length} 則）
      </summary>
      {isOpen && (
        <ol className="mt-3 flex flex-col gap-3">
          {entries.map((entry, index) => (
            <Entry entry={entry} key={index} />
          ))}
        </ol>
      )}
    </details>
  );
}
