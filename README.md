# SMC / ICT AI Trading Research & Training Platform

一套用來**研究、驗證與持續改善** SMC / ICT 交易規則的平台：收集市場資料 → 以可重現的規則引擎辨識市場結構 → 偵測交易 Setup → 建立資料集 → 訓練並評估模型 → 回測 → Paper Trading。

> **重要聲明**
>
> - 本系統是研究工具，**不包含實盤下單功能**。`LIVE_TRADING_ENABLED=true` 會讓後端拒絕啟動。
> - 歷史回測績效不代表未來獲利。
> - 系統只使用交易所的公開市場資料 API，不需要任何交易所金鑰。

---

## 目前進度

| Phase | 內容 | 狀態 |
|---|---|---|
| 1 | Project Foundation | 🟡 後端已完成並驗證；前端驗證中 |
| 2 | Market Data Engine | ⬜ 尚未開始 |
| 3 | SMC / ICT Rule Engine | ⬜ 尚未開始 |
| 4 | Setup & Dataset Engine | ⬜ 尚未開始 |
| 5 | ML Training | ⬜ 尚未開始 |
| 6 | Backtesting | ⬜ 尚未開始 |
| 7 | Paper Trading | ⬜ 尚未開始 |
| 8 | Continuous Learning & Monitoring | ⬜ 尚未開始 |

**目前可以做的事**：以 Docker Compose 啟動整個系統、查看系統健康狀態與設定。
**目前還不能做的事**：下載市場資料、SMC / ICT 分析、訓練、回測、Paper Trading（Phase 2–8）。

詳細任務、驗收標準與驗證紀錄見 [docs/DEVELOPMENT_ROADMAP.md](docs/DEVELOPMENT_ROADMAP.md)。

---

## 快速開始

需求：Docker 與 Docker Compose。

```bash
cp .env.example .env

# 產生三個必填機密，填入 .env
openssl rand -hex 24   # POSTGRES_PASSWORD
openssl rand -hex 32   # ADMIN_API_KEY
openssl rand -hex 16   # GRAFANA_ADMIN_PASSWORD

docker compose up -d --build
curl http://127.0.0.1:8000/api/v1/health
```

| 服務 | 位址 |
|---|---|
| 管理介面 | http://127.0.0.1:3000 |
| API | http://127.0.0.1:8000 |
| API 文件 | http://127.0.0.1:8000/docs |

完整的設定說明、日常操作、備份與疑難排解見 [docs/operations/DEPLOYMENT.md](docs/operations/DEPLOYMENT.md)。

---

## 技術組成

| 層 | 技術 |
|---|---|
| Backend | Python 3.12、FastAPI、SQLAlchemy 2.x（API 為 async、worker 為 sync）、Alembic |
| 背景工作 | Celery + Redis |
| 資料庫 | PostgreSQL 16 |
| Frontend | Next.js（App Router）、TypeScript、Tailwind CSS |
| 監控 | Prometheus + Grafana（選用） |
| 部署 | Docker Compose |

資料處理、機器學習與圖表相關的套件會在對應階段加入，不預先安裝未使用的依賴。

---

## 專案結構

```
backend/
  app/
    api/v1/        REST API 路由
    core/          設定、錯誤處理、權限、rate limit、指標
    database/      Engine / Session
    models/        SQLAlchemy ORM model
    schemas/       API request / response schema
    services/      應用層流程
    repositories/  資料存取
    adapters/      外部系統實作（交易所…）
    modules/       領域邏輯（各階段陸續加入）
    workers/       Celery 工作
  alembic/         資料庫 migration
  scripts/         維運腳本
  tests/           unit / integration
frontend/          Next.js 管理介面
docs/              文件
infra/             監控設定
data/              資料集與匯出檔（不納入版控）
ml/                模型與實驗紀錄（不納入版控）
```

---

## 開發

```bash
make help            # 列出所有指令
make infra           # 只啟動 PostgreSQL 與 Redis
make migrate         # 套用 migration + 建立初始參考資料
make backend-dev     # 本機啟動 API
make worker-dev      # 本機啟動 Celery worker
make frontend-dev    # 本機啟動前端
```

## 測試

```bash
make test            # 後端：單元 + 整合測試（含覆蓋率）
make test-unit       # 後端：只跑不需要外部服務的單元測試
make lint            # 後端：ruff + bandit
make frontend-check  # 前端：lint + 測試 + 建置
```

- 整合測試使用獨立的 `<POSTGRES_DB>_test` 資料庫。
- 測試會驗證：migration 可往返（upgrade → downgrade → upgrade）、ORM model 與 migration 一致。

---

## 文件

| 文件 | 內容 |
|---|---|
| [DEVELOPMENT_ROADMAP.md](docs/DEVELOPMENT_ROADMAP.md) | 各階段任務、驗收標準、實際驗證紀錄 |
| [ARCHITECTURE.md](docs/architecture/ARCHITECTURE.md) | 系統架構、模組邊界、防止 look-ahead 的設計 |
| [DATABASE_DESIGN.md](docs/architecture/DATABASE_DESIGN.md) | 資料表、索引、約束、保留政策 |
| [API_REFERENCE.md](docs/api/API_REFERENCE.md) | 已實作的 API |
| [DEPLOYMENT.md](docs/operations/DEPLOYMENT.md) | 安裝、設定、操作、備份 |

以下文件會在對應功能實作時建立（**目前不存在**，不建立空白文件）：
`SMC_RULES.md`、`ICT_MODELS.md`、`FEATURE_ENGINEERING.md`、`LABEL_GENERATION.md`、`ML_TRAINING.md`、`BACKTESTING.md`、`RISK_MANAGEMENT.md`、`PAPER_TRADING.md`。
