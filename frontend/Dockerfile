# syntax=docker/dockerfile:1

# 建置方式（build context 是 frontend/）：
#   docker build -t smc-ict-frontend:dev .
#
# BACKEND_INTERNAL_URL 與 ADMIN_API_KEY 是執行期環境變數，建置時不需要也不會寫進映像檔：
#   docker run -p 3000:3000 -e BACKEND_INTERNAL_URL=http://backend:8000 -e ADMIN_API_KEY=... smc-ict-frontend:dev

ARG NODE_IMAGE=node:24-slim

# ---- base：Node 24 與 pnpm（版本取自 package.json 的 packageManager）----
FROM ${NODE_IMAGE} AS base
ENV PNPM_HOME=/pnpm \
    PATH=/pnpm:$PATH \
    COREPACK_ENABLE_DOWNLOAD_PROMPT=0 \
    NEXT_TELEMETRY_DISABLED=1
RUN corepack enable
WORKDIR /app

# ---- deps：只有 lockfile 變動時才重新安裝 ----
FROM base AS deps
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml ./
RUN --mount=type=cache,id=pnpm-store,target=/pnpm/store \
    pnpm install --frozen-lockfile

# ---- builder：產生 .next/standalone（含靜態檔，見 scripts/copy-standalone-assets.mjs）----
FROM base AS builder
COPY --from=deps /app/node_modules ./node_modules
COPY . .
RUN pnpm build

# ---- runner：只帶 standalone 輸出，以非 root 使用者執行 ----
FROM ${NODE_IMAGE} AS runner
ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    HOSTNAME=0.0.0.0 \
    PORT=3000
WORKDIR /app
COPY --from=builder --chown=node:node /app/.next/standalone ./
USER node
EXPOSE 3000
CMD ["node", "server.js"]
