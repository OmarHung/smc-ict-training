# 常用指令。執行 `make help` 查看說明。
.DEFAULT_GOAL := help
BACKEND := backend
FRONTEND := frontend

.PHONY: help
help: ## 顯示可用指令
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  %-18s %s\n", $$1, $$2}'

# ---- Docker Compose ----
.PHONY: up
up: ## 建置並啟動整個系統
	docker compose up -d --build

.PHONY: down
down: ## 停止所有服務（保留資料）
	docker compose down

.PHONY: ps
ps: ## 查看服務狀態
	docker compose ps -a

.PHONY: logs
logs: ## 追蹤後端與 worker 日誌
	docker compose logs -f backend worker

.PHONY: infra
infra: ## 只啟動 PostgreSQL 與 Redis（本機開發 / 測試用）
	docker compose up -d postgres redis

.PHONY: health
health: ## 呼叫 readiness health check
	@curl -s http://127.0.0.1:$${API_PORT:-8000}/api/v1/health | python3 -m json.tool --no-ensure-ascii

# ---- 後端 ----
.PHONY: backend-install
backend-install: ## 安裝後端依賴
	cd $(BACKEND) && uv sync

.PHONY: migrate
migrate: ## 套用資料庫 migration 並建立初始參考資料
	cd $(BACKEND) && uv run alembic upgrade head && uv run python -m scripts.bootstrap

.PHONY: backend-dev
backend-dev: ## 本機啟動 API（自動重載）
	cd $(BACKEND) && uv run uvicorn app.main:app --reload --port 8000

.PHONY: worker-dev
worker-dev: ## 本機啟動 Celery worker
	cd $(BACKEND) && uv run celery -A app.workers.celery_app worker --loglevel=INFO

.PHONY: test
test: infra ## 執行後端測試（含覆蓋率）
	cd $(BACKEND) && uv run pytest --cov=app --cov-report=term-missing

.PHONY: test-unit
test-unit: ## 只執行不需要外部服務的單元測試
	cd $(BACKEND) && uv run pytest -m unit

.PHONY: fmt
fmt: ## 格式化後端程式碼（isort + black）
	cd $(BACKEND) && uv run isort alembic app scripts tests && uv run black alembic app scripts tests

.PHONY: lint
lint: ## 後端 lint 與安全掃描（ruff + bandit）
	cd $(BACKEND) && uv run ruff check app scripts tests alembic && uv run bandit -q -r app scripts -c pyproject.toml

# ---- 前端 ----
.PHONY: frontend-install
frontend-install: ## 安裝前端依賴
	cd $(FRONTEND) && pnpm install

.PHONY: frontend-dev
frontend-dev: ## 本機啟動前端
	cd $(FRONTEND) && pnpm dev

.PHONY: frontend-check
frontend-check: ## 前端 lint、測試與建置
	cd $(FRONTEND) && pnpm lint && pnpm test && pnpm build
