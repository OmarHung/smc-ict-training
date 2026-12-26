import { DetailSection } from "@/components/DetailList";
import { FactList } from "@/components/FactList";
import { JsonDetails } from "@/components/JsonDetails";
import type { AgentReport } from "@/types/agents";

import { describeClaimKind } from "./agentLabels";
import {
  listPayloadFacts,
  listPayloadLists,
  listPayloadStatements,
  type PayloadList,
} from "./payloadFacts";

function TextList({ title, items }: PayloadList) {
  if (items.length === 0) {
    return null;
  }
  return (
    <DetailSection heading="h4" title={title}>
      <ul className="flex list-disc flex-col gap-1.5 pl-5 break-words text-secondary">
        {items.map((item, index) => (
          // 內容來自 LLM，可能有兩項文字相同；清單不會重新排序，所以可以加上順序。
          <li key={`${index}-${item}`}>{item}</li>
        ))}
      </ul>
    </DetailSection>
  );
}

function ClaimList({ claims }: Pick<AgentReport, "claims">) {
  if (claims.length === 0) {
    return null;
  }
  return (
    <DetailSection heading="h4" title="每一項主張與依據">
      <ul className="flex flex-col gap-3">
        {claims.map((claim, index) => (
          <li className="flex flex-col gap-1" key={`${index}-${claim.claim ?? ""}`}>
            <p className="break-words text-secondary">
              {claim.kind !== null && (
                <span className="text-ink">{describeClaimKind(claim.kind)}：</span>
              )}
              {claim.claim}
            </p>
            {claim.limitations.length > 0 && (
              <p className="text-small break-words text-muted">
                限制：{claim.limitations.join("；")}
              </p>
            )}
            {claim.evidence_ids.length > 0 && (
              <p className="figure text-small break-all text-muted">
                依據：{claim.evidence_ids.join("、")}
              </p>
            )}
          </li>
        ))}
      </ul>
    </DetailSection>
  );
}

/**
 * 一個角色的報告。內容是 LLM 寫的（原文，不翻譯）：先是摘要與結論，再來是每一項主張、
 * 它不知道的事與互相矛盾的地方，最後才是原始內容。
 */
export function AgentReportView({ report }: { report: AgentReport }) {
  const payload = report.payload ?? {};
  const facts = listPayloadFacts(payload);

  return (
    <div className="flex flex-col gap-5">
      {report.summary !== null && (
        <p className="break-words whitespace-pre-wrap text-secondary">{report.summary}</p>
      )}
      {facts.length > 0 && <FactList facts={facts} />}
      {[...listPayloadStatements(payload), ...listPayloadLists(payload)].map((list) => (
        <TextList key={list.title} {...list} />
      ))}
      <ClaimList claims={report.claims} />
      <TextList items={report.unknowns} title="不知道的事" />
      <TextList items={report.conflicts} title="互相矛盾的地方" />
      <JsonDetails title="原始的報告內容" value={payload} />
    </div>
  );
}
