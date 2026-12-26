import { describe, expect, test } from "vitest";

import {
  buildKnowledgeRequest,
  INITIAL_KNOWLEDGE_VALUES,
  validateKnowledgeForm,
} from "./knowledgeFormValues";

const NOW = new Date("2026-12-27T00:00:00Z");
const VALID = {
  ...INITIAL_KNOWLEDGE_VALUES,
  slug: "smc-rules",
  title: " 規則 ",
  author: "me",
  license: "internal",
  content: "# 內容",
};

describe("buildKnowledgeRequest", () => {
  test("trims the labels and uses the current time when none was given", () => {
    expect(buildKnowledgeRequest(VALID, NOW)).toEqual({
      slug: "smc-rules",
      version: "1.0.0",
      title: "規則",
      author: "me",
      license: "internal",
      permitted_uses: ["retrieval"],
      temporal_policy: "static_definition",
      available_at: NOW.toISOString(),
      content: "# 內容",
    });
  });

  test("reads the time that was given as UTC", () => {
    const request = buildKnowledgeRequest({ ...VALID, availableAt: "2026-01-02T03:04" }, NOW);

    expect(request?.available_at).toBe("2026-01-02T03:04:00Z");
  });

  test("builds nothing while a field is wrong", () => {
    expect(buildKnowledgeRequest({ ...VALID, slug: "SMC Rules" }, NOW)).toBeNull();
  });
});

describe("validateKnowledgeForm", () => {
  test.each([
    ["slug", { slug: "-bad" }],
    ["version", { version: "有空白 1" }],
    ["title", { title: "字".repeat(201) }],
    ["permittedUses", { permittedUses: [] }],
    ["availableAt", { availableAt: "昨天" }],
    ["content", { content: "字".repeat(500_001) }],
  ])("rejects a bad %s", (field, patch) => {
    expect(Object.keys(validateKnowledgeForm({ ...VALID, ...patch }))).toEqual([field]);
  });
});
