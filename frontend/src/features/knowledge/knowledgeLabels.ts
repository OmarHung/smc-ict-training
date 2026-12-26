/** 知識庫的代碼對應的說明；不認得的代碼原樣顯示。 */

type Labels = Readonly<Record<string, string>>;

const FINDING_LABELS: Labels = {
  hidden_characters: "看不見的字元（可以用來藏指令）",
  html_comment: "HTML 註解",
  html_tag: "HTML 標籤",
  url: "外部連結",
  instruction: "像是要指揮 LLM 的句子",
};

const USE_LABELS: Labels = {
  retrieval: "檢索",
  training: "訓練",
};

const TEMPORAL_LABELS: Labels = {
  static_definition: "固定的定義",
  dated: "有時間性",
};

export const describeFinding = (code: string) => FINDING_LABELS[code] ?? code;
export const describeTemporalPolicy = (code: string) => TEMPORAL_LABELS[code] ?? code;
export const describeUses = (codes: readonly string[]) =>
  codes.map((code) => USE_LABELS[code] ?? code).join("、");
