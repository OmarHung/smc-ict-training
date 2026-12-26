// @vitest-environment happy-dom
import { screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";

import { fill, postedBody, press } from "@/test/formActions";
import {
  KNOWLEDGE_PATHS,
  RAW_KNOWLEDGE_HIT,
  RAW_PENDING_SOURCE,
  RAW_PENDING_SOURCE_DETAIL,
  RAW_SOURCE,
  RAW_SOURCE_DETAIL,
} from "@/test/knowledgeFixtures";
import { renderWithProviders } from "@/test/renderWithProviders";
import { BACKEND_UNREACHABLE_RESPONSE, stubBackend, successResponse } from "@/test/stubBackend";

import { KnowledgeDashboard } from "./KnowledgeDashboard";
import { KnowledgeSourcePage } from "./KnowledgeSourcePage";

const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));
vi.mock("next/link", () => import("@/test/LinkStub"));

afterEach(() => vi.unstubAllGlobals());

describe("KnowledgeDashboard", () => {
  test("counts the sources and warns about pending ones that were cleaned", async () => {
    stubBackend({ [KNOWLEDGE_PATHS.sources]: successResponse([RAW_SOURCE, RAW_PENDING_SOURCE]) });
    renderWithProviders(<KnowledgeDashboard />);

    expect(await screen.findByText("1 份已核准、1 份等待審核。")).toBeTruthy();
    expect(screen.getByText(/核准之前請仔細看過內容/)).toBeTruthy();
  });

  test("points out every field that is missing and sends nothing", async () => {
    const fetchMock = stubBackend({ [KNOWLEDGE_PATHS.sources]: successResponse([]) });
    renderWithProviders(<KnowledgeDashboard />);

    press("匯入（等待審核）");

    expect(screen.getAllByText("請填 1 到 200 個字。")).toHaveLength(3);
    expect(screen.getByText("請貼上 Markdown 內容。")).toBeTruthy();
    expect(postedBody(fetchMock, KNOWLEDGE_PATHS.sources)).toBeUndefined();
  });

  test("shows why the backend refused an import", async () => {
    stubBackend({ [KNOWLEDGE_PATHS.sources]: BACKEND_UNREACHABLE_RESPONSE });
    renderWithProviders(<KnowledgeDashboard />);
    fill("標題", "文章");
    fill("代號 slug", "post");
    fill("作者", "me");
    fill("授權", "internal");
    fill("內容（Markdown）", "# 標題");

    press("匯入（等待審核）");

    expect(await screen.findByText("匯入的請求失敗")).toBeTruthy();
    expect(push).not.toHaveBeenCalled();
  });

  test("searches only when asked, with the same index the agents use", async () => {
    const fetchMock = stubBackend({
      [KNOWLEDGE_PATHS.sources]: successResponse([RAW_SOURCE]),
      [KNOWLEDGE_PATHS.search("order+block")]: successResponse([RAW_KNOWLEDGE_HIT]),
      [KNOWLEDGE_PATHS.search("nothing")]: successResponse([]),
      [KNOWLEDGE_PATHS.search("broken")]: BACKEND_UNREACHABLE_RESPONSE,
    });
    renderWithProviders(<KnowledgeDashboard />);

    fill("想查的內容", "a");
    press("檢索");
    expect(screen.getByText("請輸入 2 到 300 個字。")).toBeTruthy();
    fill("想查的內容", " order block ");
    press("檢索");
    expect(await screen.findByText(RAW_KNOWLEDGE_HIT.content)).toBeTruthy();
    fill("想查的內容", "nothing");
    press("檢索");
    expect(await screen.findByText(/沒有找到相關的內容/)).toBeTruthy();
    fill("想查的內容", "broken");
    press("檢索");
    expect(await screen.findByText("檢索失敗")).toBeTruthy();
    expect(fetchMock.mock.calls.filter(([path]) => path.includes("/search"))).toHaveLength(3);
  });
});

describe("KnowledgeSourcePage", () => {
  test("lists what was removed and approves only after a confirmation", async () => {
    const path = KNOWLEDGE_PATHS.source(RAW_PENDING_SOURCE.id);
    const fetchMock = stubBackend({
      [path]: successResponse(RAW_PENDING_SOURCE_DETAIL),
      [`${path}/approve`]: successResponse({ ...RAW_PENDING_SOURCE, status: "approved" }),
    });
    renderWithProviders(<KnowledgeSourcePage sourceId={RAW_PENDING_SOURCE.id} />);

    expect(await screen.findByText("像是要指揮 LLM 的句子")).toBeTruthy();
    expect(screen.getByText("最後一根反向 K 線。")).toBeTruthy();
    press("核准");
    expect(postedBody(fetchMock, `${path}/approve`)).toBeUndefined();
    press("確定核准");
    await waitFor(() => expect(postedBody(fetchMock, `${path}/approve`)).toBeNull());
  });

  test("an approved source can only be revoked", async () => {
    const path = KNOWLEDGE_PATHS.source(RAW_SOURCE.id);
    const fetchMock = stubBackend({
      [path]: successResponse(RAW_SOURCE_DETAIL),
      [`${path}/revoke`]: successResponse({ ...RAW_SOURCE, status: "revoked" }),
    });
    renderWithProviders(<KnowledgeSourcePage sourceId={RAW_SOURCE.id} />);
    await screen.findByRole("button", { name: "撤回" });

    expect(screen.queryByRole("button", { name: "核准" })).toBeNull();
    press("撤回");
    press("確定撤回");
    await waitFor(() => expect(postedBody(fetchMock, `${path}/revoke`)).toBeNull());
  });

  test("a revoked source offers no action", async () => {
    stubBackend({
      [KNOWLEDGE_PATHS.source(RAW_SOURCE.id)]: successResponse({
        ...RAW_SOURCE_DETAIL,
        status: "revoked",
      }),
    });
    renderWithProviders(<KnowledgeSourcePage sourceId={RAW_SOURCE.id} />);

    expect(await screen.findByText(/已經撤回，不能再核准/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "撤回" })).toBeNull();
  });
});
