"use client";

import { useState } from "react";

import { Button } from "@/components/Button";
import { ConfirmAction } from "@/components/ConfirmAction";
import { ResourceCard } from "@/components/ResourceCard";
import { StatusBadge } from "@/components/StatusBadge";
import { SubmitError } from "@/components/SubmitError";
import { TextField } from "@/components/TextField";
import { FailureNote } from "@/features/agents/cells";
import { useCreateProposal, useProposals, useReviewProposal } from "@/hooks/useResearch";
import { formatUtcMinute } from "@/lib/format";
import { toResourceView } from "@/lib/resourceView";
import { toApiError } from "@/services/apiError";
import type { Proposal, ResearchCatalog } from "@/types/research";

import { describePattern, describeVariant, presentProposal } from "./researchLabels";

/** 與後端的 ProposalRequest、ProposalReviewRequest 相同。 */
const MIN_FOCUS_LENGTH = 2;
const MAX_FOCUS_LENGTH = 200;
const MAX_NOTE_LENGTH = 2_000;
const NOTE_ROWS = 2;

const isUnfinished = ({ status }: Proposal) => status === "pending" || status === "running";

function ProposalRequestForm({ isWriting }: { isWriting: boolean }) {
  const mutation = useCreateProposal();
  const [focus, setFocus] = useState("");
  const [hasTried, setHasTried] = useState(false);
  const text = focus.trim();
  const isValid =
    text === "" || (text.length >= MIN_FOCUS_LENGTH && text.length <= MAX_FOCUS_LENGTH);
  const submit = () => {
    setHasTried(true);
    if (isValid) {
      mutation.mutate(text === "" ? null : text);
    }
  };

  return (
    <div className="flex flex-col items-start gap-4 px-card pb-card">
      <p className="text-secondary">
        由本機的模型提出想法，不會產生 API 費用。它只能從固定的條件裡選，重複或已經有結論的會被擋下。
        登記之後內容固定，等新的行情累積夠了才檢驗。
      </p>
      <div className="w-full max-w-xl">
        <TextField
          error={
            hasTried && !isValid
              ? `請填 ${MIN_FOCUS_LENGTH} 到 ${MAX_FOCUS_LENGTH} 個字，或留空。`
              : undefined
          }
          hint="可以不填，由模型自己選。"
          label="想研究的方向"
          onChange={setFocus}
          value={focus}
        />
      </div>
      <Button disabled={isWriting || mutation.isPending} onClick={submit}>
        {isWriting || mutation.isPending ? "正在寫草案…" : "請 LLM 提一份草案"}
      </Button>
      {mutation.error !== null && (
        <SubmitError error={toApiError(mutation.error)} title="沒有送出" />
      )}
    </div>
  );
}

function ReviewActions({ id }: Pick<Proposal, "id">) {
  const register = useReviewProposal();
  const reject = useReviewProposal();
  const [note, setNote] = useState("");
  const text = note.trim();
  const isTooLong = text.length > MAX_NOTE_LENGTH;
  const review = { id, note: text === "" ? null : text };

  return (
    <div className="flex flex-col gap-4">
      <TextField
        error={isTooLong ? `最多 ${MAX_NOTE_LENGTH.toLocaleString("en-US")} 個字。` : undefined}
        hint="可以不填。"
        label="審核的說明"
        onChange={setNote}
        rows={NOTE_ROWS}
        value={note}
      />
      <div className="flex flex-wrap items-start gap-4">
        <ConfirmAction
          canOpen={() => !isTooLong}
          confirmLabel="確定登記草案"
          error={register.error}
          isPending={register.isPending}
          label="登記這份草案"
          onConfirm={() => register.mutate({ ...review, action: "register" })}
        >
          <p>登記之後不能修改或撤回。現在不會用看過的行情檢驗，要等新的行情累積夠了才做。</p>
        </ConfirmAction>
        <ConfirmAction
          canOpen={() => !isTooLong}
          confirmLabel="確定退回"
          error={reject.error}
          isPending={reject.isPending}
          label="退回這份草案"
          onConfirm={() => reject.mutate({ ...review, action: "reject" })}
        >
          <p>紀錄會保留，之後也不會再接受相同的想法。</p>
        </ConfirmAction>
      </div>
    </div>
  );
}

type ProposalItemProps = {
  item: Proposal;
  catalog: ResearchCatalog | undefined;
};

function ProposalContent({
  proposal,
  catalog,
}: {
  proposal: NonNullable<Proposal["proposal"]>;
  catalog: ResearchCatalog | undefined;
}) {
  const facts = [
    { label: "假設", value: proposal.hypothesis },
    { label: "可能的原因", value: proposal.mechanism },
    { label: "怎樣算不成立", value: proposal.rejection_criteria },
  ];
  return (
    <>
      <dl className="flex flex-col gap-3">
        {facts.map(({ label, value }) => (
          <div className="flex flex-col gap-1" key={label}>
            <dt className="text-small text-muted">{label}</dt>
            <dd className="break-words text-secondary">{value}</dd>
          </div>
        ))}
      </dl>
      <ul aria-label="條件" className="flex flex-col gap-1 text-ink">
        {proposal.variants.map((conditions, index) => (
          <li className="figure break-words" key={index}>
            {proposal.timeframe} {describePattern(proposal.pattern, catalog)}：
            {describeVariant(conditions, catalog)}
          </li>
        ))}
      </ul>
    </>
  );
}

function ProposalItem({ item, catalog }: ProposalItemProps) {
  const author = item.is_simulated ? "離線 provider（不是 LLM）" : item.model;
  const fallback = item.status === "failed" ? "沒有產生草案" : "正在寫…";
  return (
    <li className="flex flex-col gap-4 border-t border-border px-card py-4">
      <div className="flex items-start justify-between gap-4">
        <div className="min-w-0">
          <h3 className="font-medium break-words text-ink">{item.proposal?.title ?? fallback}</h3>
          <p className="figure text-small break-words text-muted">
            {formatUtcMinute(item.created_at)} · {author}
            {item.focus !== null && ` · 方向：${item.focus}`}
          </p>
        </div>
        <StatusBadge {...presentProposal(item)} />
      </div>
      {item.error_message !== null && <FailureNote message={item.error_message} />}
      {item.problems?.map((problem) => (
        <FailureNote key={problem} message={problem} />
      ))}
      {item.proposal !== null && <ProposalContent catalog={catalog} proposal={item.proposal} />}
      {item.review_note !== null && (
        <p className="break-words whitespace-pre-wrap text-secondary">
          <span className="text-ink">審核的說明：</span>
          <span>{item.review_note}</span>
        </p>
      )}
      {item.review_status === "draft" && <ReviewActions id={item.id} />}
    </li>
  );
}

/** LLM 提出的研究草案：請它寫一份、看檢查的結果，以及人工登記或退回。 */
export function ProposalsCard({ catalog }: { catalog: ResearchCatalog | undefined }) {
  const query = useProposals();
  return (
    <ResourceCard
      errorTitle="無法取得研究草案"
      onRetry={() => void query.refetch()}
      title="LLM 提出的草案"
      view={toResourceView(query, "keep")}
    >
      {(proposals) =>
        proposals === null ? (
          <p className="px-card pb-card text-muted">正在讀取…</p>
        ) : (
          <>
            <ProposalRequestForm isWriting={proposals.some(isUnfinished)} />
            {proposals.length === 0 ? (
              <p className="px-card pb-card text-muted">還沒有任何草案。</p>
            ) : (
              <ul aria-label="研究草案">
                {proposals.map((item) => (
                  <ProposalItem catalog={catalog} item={item} key={item.id} />
                ))}
              </ul>
            )}
          </>
        )
      }
    </ResourceCard>
  );
}
