"use client";

import { useState } from "react";

import { ConfirmAction } from "@/components/ConfirmAction";
import { TextField } from "@/components/TextField";
import { useReviewReflection } from "@/hooks/useMemory";
import type { MemoryReflection } from "@/types/memory";

/** 與後端的 ReflectionReviewRequest 相同。 */
const MAX_NOTE_LENGTH = 2_000;
const NOTE_ROWS = 3;

function DraftActions({ id }: Pick<MemoryReflection, "id">) {
  const approve = useReviewReflection();
  const reject = useReviewReflection();
  const [note, setNote] = useState("");
  const isTooLong = note.trim().length > MAX_NOTE_LENGTH;
  const payload = note.trim() === "" ? null : note.trim();

  return (
    <div className="flex flex-col gap-4">
      <TextField
        error={isTooLong ? `最多 ${MAX_NOTE_LENGTH.toLocaleString("en-US")} 個字。` : undefined}
        hint="可以不填。核准之後會和反思一起被檢索到。"
        label="審核的補充說明"
        onChange={setNote}
        rows={NOTE_ROWS}
        value={note}
      />
      <ConfirmAction
        canOpen={() => !isTooLong}
        confirmLabel="確定核准"
        error={approve.error}
        isPending={approve.isPending}
        label="核准這份反思"
        onConfirm={() => approve.mutate({ id, action: "approve", note: payload })}
      >
        <p>核准之後，Agent 之後判斷類似的 Setup 時會讀到它。</p>
      </ConfirmAction>
      <ConfirmAction
        canOpen={() => !isTooLong}
        confirmLabel="確定退回"
        error={reject.error}
        isPending={reject.isPending}
        label="退回這份反思"
        onConfirm={() => reject.mutate({ id, action: "reject", note: payload })}
      >
        <p>退回之後 Agent 讀不到它，也不能再核准。紀錄會保留。</p>
      </ConfirmAction>
    </div>
  );
}

function RevokeAction({ id }: Pick<MemoryReflection, "id">) {
  const revoke = useReviewReflection();
  return (
    <ConfirmAction
      confirmLabel="確定撤回"
      error={revoke.error}
      isPending={revoke.isPending}
      label="撤回這份反思"
      onConfirm={() => revoke.mutate({ id, action: "revoke", note: null })}
    >
      <p>撤回之後 Agent 不再讀得到它，也不能再核准。紀錄會保留。</p>
    </ConfirmAction>
  );
}

/** 等待審核的可以核准或退回，已核准的可以撤回，其他的沒有動作。 */
export function ReflectionReviewActions({
  reflection: { id, review_status: status },
}: {
  reflection: Pick<MemoryReflection, "id" | "review_status">;
}) {
  if (status === "draft") {
    return <DraftActions id={id} />;
  }
  return status === "approved" ? <RevokeAction id={id} /> : null;
}
