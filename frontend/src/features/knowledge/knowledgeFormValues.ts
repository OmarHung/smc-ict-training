import { compactErrors, hasErrors, parseUtcInput, type FieldErrors } from "@/lib/formInput";
import type { KnowledgeSourceRequest, PermittedUse, TemporalPolicy } from "@/types/knowledge";

/** 以下規則與後端的 KnowledgeSourceRequest 相同。 */
const SLUG_PATTERN = /^[a-z0-9][a-z0-9_-]{0,63}$/;
const VERSION_PATTERN = /^[A-Za-z0-9][A-Za-z0-9_.-]{0,31}$/;
const MAX_LABEL_LENGTH = 200;
const MAX_CONTENT_LENGTH = 500_000;

export interface KnowledgeFormValues {
  slug: string;
  version: string;
  title: string;
  author: string;
  license: string;
  permittedUses: PermittedUse[];
  temporalPolicy: TemporalPolicy;
  /** `datetime-local` 的值，當成 UTC；空白表示現在。 */
  availableAt: string;
  content: string;
}

export const INITIAL_KNOWLEDGE_VALUES: KnowledgeFormValues = {
  slug: "",
  version: "1.0.0",
  title: "",
  author: "",
  license: "",
  permittedUses: ["retrieval"],
  temporalPolicy: "static_definition",
  availableAt: "",
  content: "",
};

export type KnowledgeField = Exclude<keyof KnowledgeFormValues, "temporalPolicy">;

function validateLabel(text: string): string | undefined {
  const { length } = text.trim();
  return length === 0 || length > MAX_LABEL_LENGTH
    ? `請填 1 到 ${MAX_LABEL_LENGTH} 個字。`
    : undefined;
}

function validateContent(content: string): string | undefined {
  if (content.trim() === "") {
    return "請貼上 Markdown 內容。";
  }
  return content.length > MAX_CONTENT_LENGTH
    ? `最多 ${MAX_CONTENT_LENGTH.toLocaleString("en-US")} 個字，請拆成幾份。`
    : undefined;
}

export function validateKnowledgeForm(values: KnowledgeFormValues): FieldErrors<KnowledgeField> {
  return compactErrors<KnowledgeField>({
    slug: SLUG_PATTERN.test(values.slug.trim())
      ? undefined
      : "請用小寫英文、數字、底線或連字號，最多 64 個字。",
    version: VERSION_PATTERN.test(values.version.trim())
      ? undefined
      : "請用英文、數字、底線、點或連字號，最多 32 個字。",
    title: validateLabel(values.title),
    author: validateLabel(values.author),
    license: validateLabel(values.license),
    permittedUses: values.permittedUses.length === 0 ? "至少選一種用途。" : undefined,
    availableAt:
      values.availableAt !== "" && parseUtcInput(values.availableAt) === null
        ? "時間的格式不對。"
        : undefined,
    content: validateContent(values.content),
  });
}

/** 有任何一項不合規則時回傳 null。`now` 是留白時使用的時間。 */
export function buildKnowledgeRequest(
  values: KnowledgeFormValues,
  now: Date,
): KnowledgeSourceRequest | null {
  if (hasErrors(validateKnowledgeForm(values))) {
    return null;
  }
  return {
    slug: values.slug.trim(),
    version: values.version.trim(),
    title: values.title.trim(),
    author: values.author.trim(),
    license: values.license.trim(),
    permitted_uses: values.permittedUses,
    temporal_policy: values.temporalPolicy,
    available_at: parseUtcInput(values.availableAt) ?? now.toISOString(),
    content: values.content,
  };
}
