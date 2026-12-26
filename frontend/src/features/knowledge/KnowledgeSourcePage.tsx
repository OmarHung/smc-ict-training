"use client";

import { Card } from "@/components/Card";
import { ConfirmAction } from "@/components/ConfirmAction";
import { DetailPage } from "@/components/DetailPage";
import { FactList, type Fact } from "@/components/FactList";
import { StatusBadge } from "@/components/StatusBadge";
import { shortDigest } from "@/features/agents/recordFacts";
import { KNOWLEDGE_HREF } from "@/features/agents/routes";
import {
  useApproveKnowledgeSource,
  useKnowledgeSource,
  useRevokeKnowledgeSource,
} from "@/hooks/useKnowledge";
import { EMPTY_VALUE, formatCount, formatUtcMinute } from "@/lib/format";
import { toResourceView } from "@/lib/resourceView";
import { KNOWLEDGE_STATUS_PRESENTATION } from "@/lib/status";
import type { KnowledgeSourceDetail } from "@/types/knowledge";

import { describeFinding, describeTemporalPolicy, describeUses } from "./knowledgeLabels";

type SourceProps = {
  source: KnowledgeSourceDetail;
};

function listSourceFacts(source: KnowledgeSourceDetail): Fact[] {
  const moment = (value: string | null) => (value === null ? EMPTY_VALUE : formatUtcMinute(value));
  return [
    { label: "代號", value: source.slug },
    { label: "版本", value: source.version },
    { label: "作者", value: source.author },
    { label: "授權", value: source.license },
    { label: "允許的用途", value: describeUses(source.permitted_uses) },
    { label: "時間性", value: describeTemporalPolicy(source.temporal_policy) },
    { label: "可以知道的時間", value: moment(source.available_at) },
    { label: "內容指紋", value: shortDigest(source.content_hash) },
    { label: "匯入", value: `${moment(source.created_at)} · ${source.created_by}` },
    {
      label: "審核",
      value:
        source.reviewed_at === null
          ? EMPTY_VALUE
          : `${moment(source.reviewed_at)} · ${source.reviewed_by ?? EMPTY_VALUE}`,
    },
    { label: "撤回", value: moment(source.revoked_at) },
  ];
}

function Findings({ findings }: Pick<KnowledgeSourceDetail, "findings">) {
  if (findings.length === 0) {
    return null;
  }
  return (
    <div className="rounded-chip bg-warning-bg px-3 py-2 text-small text-warning">
      <p>匯入時移除了這些東西，請確認這份來源可以信任：</p>
      <ul className="mt-1 list-disc pl-5">
        {findings.map((finding) => (
          <li key={finding}>{describeFinding(finding)}</li>
        ))}
      </ul>
    </div>
  );
}

/** 等待審核的可以核准或撤回；已核准的只能撤回；撤回之後不能再做任何事。 */
function SourceActions({ source }: SourceProps) {
  const approve = useApproveKnowledgeSource();
  const revoke = useRevokeKnowledgeSource();

  if (source.status === "revoked") {
    return <p className="text-muted">已經撤回，不能再核准。要使用同樣的內容，請用新的版本匯入。</p>;
  }
  return (
    <div className="flex flex-col gap-4">
      {source.status === "pending" && (
        <ConfirmAction
          confirmLabel="確定核准"
          error={approve.error}
          isPending={approve.isPending}
          label="核准"
          onConfirm={() => approve.mutate(source.id)}
        >
          <p>核准之後，Agent 就可以檢索與引用這份內容。請先看過下面的每一段。</p>
        </ConfirmAction>
      )}
      <ConfirmAction
        confirmLabel="確定撤回"
        error={revoke.error}
        isPending={revoke.isPending}
        label="撤回"
        onConfirm={() => revoke.mutate(source.id)}
      >
        <p>撤回之後 Agent 不再檢索得到，而且不能再核准。紀錄會保留。</p>
      </ConfirmAction>
    </div>
  );
}

function Chunks({ source }: SourceProps) {
  return (
    <Card title={`內容（${formatCount(source.chunks.length)} 段）`}>
      <ol className="flex flex-col">
        {source.chunks.map((chunk) => (
          <li
            className="flex flex-col gap-2 border-t border-rule px-card py-4"
            key={chunk.chunk_key}
          >
            <h3 className="text-ink">{chunk.heading}</h3>
            <p className="max-w-prose break-words whitespace-pre-wrap text-secondary">
              {chunk.content}
            </p>
            <p className="figure text-small text-muted">
              第 {chunk.line_start}–{chunk.line_end} 行
            </p>
          </li>
        ))}
      </ol>
    </Card>
  );
}

/** 一份知識來源：審核的狀態，以及清理之後實際會給 Agent 看的每一段。 */
export function KnowledgeSourcePage({ sourceId }: { sourceId: string }) {
  const query = useKnowledgeSource(sourceId);

  return (
    <DetailPage
      backHref={KNOWLEDGE_HREF}
      backLabel="返回知識庫"
      noun="來源"
      onRefresh={() => void query.refetch()}
      summary={(source) => `${KNOWLEDGE_STATUS_PRESENTATION[source.status].label}。`}
      title={(source) => source.title}
      view={toResourceView(query, "keep")}
    >
      {(source) => (
        <>
          <Card
            aside={<StatusBadge {...KNOWLEDGE_STATUS_PRESENTATION[source.status]} />}
            title="來源的資料"
          >
            <div className="flex flex-col gap-5 px-card pb-card">
              <Findings findings={source.findings} />
              <FactList facts={listSourceFacts(source)} />
              <SourceActions source={source} />
            </div>
          </Card>
          <Chunks source={source} />
        </>
      )}
    </DetailPage>
  );
}
