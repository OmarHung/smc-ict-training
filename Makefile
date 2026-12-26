# 常用指令。執行 `make help` 查看說明。
.DEFAULT_GOAL := help
BACKEND := backend
FRONTEND := frontend

# macOS：LightGBM 需要 OpenMP 執行庫（libomp），系統沒有內建。scikit-learn 的套件裡附了一份，
# 這裡直接借用，不必另外 `brew install libomp`。Linux（含 Docker 映像）用系統的 libgomp，不需要這個。
# macOS 在經過 /bin/sh 這類系統程式時會清掉 DYLD_* 變數，所以後端指令一律寫成
# `python -m <工具>`，由 Python 直接啟動，不走 `uv run pytest` 那種 shell 包裝的進入點。
ifeq ($(shell uname -s),Darwin)
OMP_ENV := DYLD_FALLBACK_LIBRARY_PATH="$$(echo "$$PWD"/.venv/lib/python*/site-packages/sklearn/.dylibs)"
endif
# MLflow 匯入時會印一行給 AI 助理看的提示，與這個專案無關，關掉。
PY := MLFLOW_DISABLE_AGENT_HINT=1 $(OMP_ENV) uv run python -m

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

.PHONY: mlflow
mlflow: ## 只啟動 MLflow（本機直接執行 worker 時要記錄實驗才需要）
	docker compose up -d mlflow

.PHONY: health
health: ## 呼叫 readiness health check
	@curl -s http://127.0.0.1:$${API_PORT:-8000}/api/v1/health | python3 -m json.tool --no-ensure-ascii

# ---- 後端 ----
.PHONY: backend-install
backend-install: ## 安裝後端依賴
	cd $(BACKEND) && uv sync

.PHONY: migrate
migrate: ## 套用資料庫 migration 並建立初始參考資料
	cd $(BACKEND) && $(PY) alembic upgrade head && $(PY) scripts.bootstrap

.PHONY: backend-dev
backend-dev: ## 本機啟動 API（自動重載）
	cd $(BACKEND) && $(PY) uvicorn app.main:app --reload --port 8000

.PHONY: worker-dev
worker-dev: ## 本機啟動 Celery worker
	cd $(BACKEND) && $(PY) celery -A app.workers.celery_app worker --loglevel=INFO

.PHONY: test
test: infra ## 執行後端測試（含覆蓋率）
	cd $(BACKEND) && $(PY) pytest --cov=app --cov-report=term-missing

.PHONY: test-unit
test-unit: ## 只執行不需要外部服務的單元測試
	cd $(BACKEND) && $(PY) pytest -m unit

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
