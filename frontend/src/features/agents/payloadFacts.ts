import type { Fact } from "@/components/FactList";
import type { RawSpec } from "@/types/agents";

import { describePayloadField } from "./agentLabels";

/** 角色報告裡一定要看的單一值與清單；其餘（編號、逐週期的明細）留在原始內容裡。 */
const VALUE_FIELDS: readonly string[] = [
  "decision",
  "verdict",
  "status",
  "htf_bias",
  "alignment",
  "reliability",
  "evidence_sufficiency",
  "assessment",
  "original_hypothesis_status",
  "confidence_kind",
  "expires_at",
];

const LIST_FIELDS: readonly string[] = [
  "reason_codes",
  "invalidation_conditions",
  "required_next_events",
  "wait_conditions",
  "waiting_for",
  "required_checks",
  "warnings",
  "limitations",
  "adjustment_suggestions",
  "research_proposals",
];

export interface PayloadList {
  title: string;
  items: string[];
}

export function listPayloadFacts(payload: RawSpec): Fact[] {
  return VALUE_FIELDS.flatMap((field) => {
    const value = payload[field];
    return typeof value === "string" ? [{ label: describePayloadField(field), value }] : [];
  });
}

/** 有內容的文字清單；空的清單不列出。 */
export function listPayloadLists(payload: RawSpec): PayloadList[] {
  return LIST_FIELDS.flatMap((field) => {
    const value = payload[field];
    const items = Array.isArray(value)
      ? value.filter((item): item is string => typeof item === "string")
      : [];
    return items.length === 0 ? [] : [{ title: describePayloadField(field), items }];
  });
}

function readText(record: unknown, field: string): string | null {
  const value =
    typeof record === "object" && record !== null ? Reflect.get(record, field) : undefined;
  return typeof value === "string" ? value : null;
}

/** 反證的異議、推理的假設、反思的可能解釋：每一項取出主要的說明。 */
const STATEMENT_FIELDS: readonly { field: string; title: string; text: string; tag: string }[] = [
  { field: "objections", title: "異議", text: "description", tag: "severity" },
  { field: "hypotheses", title: "假設", text: "thesis", tag: "direction" },
  { field: "violations", title: "違反的限制", text: "message", tag: "code" },
  { field: "possible_explanations", title: "可能的解釋", text: "text", tag: "uncertainty" },
];

export function listPayloadStatements(payload: RawSpec): PayloadList[] {
  return STATEMENT_FIELDS.flatMap(({ field, title, text, tag }) => {
    const value = payload[field];
    const items = (Array.isArray(value) ? value : []).flatMap((item) => {
      const statement = readText(item, text);
      const label = readText(item, tag);
      if (statement === null) {
        return [];
      }
      return [label === null ? statement : `${statement}（${label}）`];
    });
    return items.length === 0 ? [] : [{ title, items }];
  });
}
