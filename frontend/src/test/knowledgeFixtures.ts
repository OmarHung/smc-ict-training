import { RAW_REPORT, RAW_TRANSCRIPT } from "./agentFixtures";
import { RAW_SIGNAL_DETAIL } from "./paperFixtures";

/** 知識庫與交易記憶測試用的後端回應。 */

const KNOWLEDGE = "/api/v1/knowledge";
export const KNOWLEDGE_PATHS = {
  sources: `${KNOWLEDGE}/sources`,
  source: (id: string) => `${KNOWLEDGE}/sources/${id}`,
  search: (query: string) => `${KNOWLEDGE}/search?q=${query}`,
} as const;

export const RAW_SOURCE = {
  id: "source-1",
  slug: "smc-rules",
  version: "1.0.0",
  title: "SMC 規則的定義",
  author: "project",
  license: "internal",
  permitted_uses: ["retrieval", "training"],
  temporal_policy: "static_definition",
  available_at: "2020-01-01T00:00:00Z",
  content_hash: "6bc2fa13f88300000000",
  findings: [],
  status: "approved",
  created_by: "admin",
  created_at: "2026-12-26T12:58:00Z",
  reviewed_by: "admin",
  reviewed_at: "2026-12-26T13:00:00Z",
  revoked_at: null,
};
export const RAW_PENDING_SOURCE = {
  ...RAW_SOURCE,
  id: "source-2",
  title: "外部文章",
  status: "pending",
  findings: ["instruction", "url"],
  reviewed_by: null,
  reviewed_at: null,
};
const CHUNKS = [
  {
    chunk_key: "c1",
    position: 0,
    heading: "Order Block",
    content: "最後一根反向 K 線。",
    line_start: 1,
    line_end: 4,
  },
];
export const RAW_SOURCE_DETAIL = { ...RAW_SOURCE, chunks: CHUNKS };
export const RAW_PENDING_SOURCE_DETAIL = { ...RAW_PENDING_SOURCE, chunks: CHUNKS };
export const RAW_KNOWLEDGE_HIT = {
  chunk_id: "c1",
  source_id: RAW_SOURCE.id,
  source_title: RAW_SOURCE.title,
  source_version: "1.0.0",
  heading: "Order Block",
  content: "最後一根反向 K 線。",
  score: 1.25,
};

const MEMORY = "/api/v1/memory";
export const MEMORY_PATHS = {
  episodes: (query = "") => `${MEMORY}/episodes?limit=21&offset=0${query}`,
  episode: (id: string) => `${MEMORY}/episodes/${id}`,
  drafts: `${MEMORY}/reflections?review_status=draft`,
  reflection: (id: string) => `${MEMORY}/reflections/${id}`,
  search: (query: string) => `${MEMORY}/search?q=${query}`,
} as const;

export const RAW_EPISODE = {
  id: "episode-1",
  origin: "paper",
  agent_run_id: null,
  account_id: "account-1",
  setup_id: "06f4a2077c9256d7e2598c39",
  symbol: "ETH-USDT-SWAP",
  definition: "silver_bullet_5m",
  timeframe: "5m",
  direction: "short",
  trend: "sideway",
  volatility: "normal_volatility",
  sessions: ["london"],
  decision: "sell",
  decision_reason: "all_checks_passed",
  decision_at: "2026-12-26T08:25:00Z",
  available_at: "2026-12-26T09:15:00Z",
  outcome: "stop_loss",
  net_r: -1.1,
  is_hypothetical: false,
  is_simulated: false,
  created_at: "2026-12-26T16:22:09Z",
};
/** LLM 審查得到的案例：結果是假設照計畫下單的，沒有逐項檢查。 */
export const RAW_REVIEW_EPISODE = {
  ...RAW_EPISODE,
  id: "episode-2",
  origin: "review",
  agent_run_id: "run-1",
  account_id: null,
  trend: null,
  volatility: null,
  sessions: [],
  decision: "reject",
  decision_reason: "agent_reject",
  outcome: "tp_first",
  net_r: 1.8,
  is_hypothetical: true,
  is_simulated: true,
};

export const RAW_REFLECTION = {
  id: "reflection-1",
  episode_id: RAW_EPISODE.id,
  status: "succeeded",
  review_status: "draft",
  provider: "anthropic",
  model: "claude-opus-5-6",
  effort: "medium",
  is_simulated: false,
  max_total_tokens: 100_000,
  input_tokens: 10,
  output_tokens: 10,
  cache_read_tokens: 0,
  cache_write_tokens: 0,
  estimated_cost_usd: 0.05,
  attempts: 1,
  error_message: null,
  requested_by: "admin",
  created_at: "2026-12-26T17:44:35Z",
  started_at: "2026-12-26T17:44:35Z",
  finished_at: "2026-12-26T17:44:36Z",
  review_note: null,
  reviewed_by: null,
  reviewed_at: null,
  revoked_at: null,
};
export const RAW_REFLECTION_DETAIL = {
  ...RAW_REFLECTION,
  prompt_digest: "abc",
  report: RAW_REPORT,
  transcript: RAW_TRANSCRIPT,
};

export const RAW_EPISODE_DETAIL = {
  ...RAW_EPISODE,
  definition_version: "1.0.0",
  original: {
    setup: RAW_SIGNAL_DETAIL.setup,
    checks: [{ name: "risk_reward", passed: true, detail: "風險報酬比 2.00" }],
    risk_checks: [{ name: "max_drawdown", passed: true, detail: "目前回撤 0%", scope: "account" }],
  },
  result: {
    gross_r: -0.9,
    net_pnl: -12.5,
    entry_price: 1567.18,
    exit_price: 1571.37,
    entry_time: "2026-12-26T08:30:00Z",
    exit_time: "2026-12-26T09:15:00Z",
    notes: [],
  },
  versions: { rule: "1.0.0" },
  reflections: [RAW_REFLECTION],
};
export const RAW_REVIEW_EPISODE_DETAIL = {
  ...RAW_REVIEW_EPISODE,
  definition_version: "1.0.0",
  original: { setup: null, failed_checks: [] },
  result: { gross_r: 2, mfe_r: 2.1, mae_r: -0.3 },
  versions: {},
  reflections: [],
};
export const RAW_MEMORY_SEARCH = {
  episodes: [
    {
      memory_id: `mem-${RAW_EPISODE.id}`,
      origin: "paper",
      instrument: RAW_EPISODE.symbol,
      setup_type: RAW_EPISODE.definition,
      timeframe: "5m",
      direction: "short",
      decision: "sell",
      decision_at: RAW_EPISODE.decision_at,
      outcome: "stop_loss",
      net_r: -1.1,
    },
  ],
  summary: { matched_count: 1, resolved_trades: 1, wins: 0, average_net_r: -1.1 },
};
