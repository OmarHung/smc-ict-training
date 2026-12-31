"""應用程式設定。

所有設定都來自環境變數（或 repo 根目錄的 `.env`），程式碼內不放任何機密。
"""

from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal, Self
from urllib.parse import urlsplit

from pydantic import AwareDatetime, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

APP_VERSION = "0.1.0"

# backend/app/core/config.py -> parents[2] 是 backend/，parents[3] 是 repo 根目錄
BACKEND_DIR = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_DIR.parent

CsvList = Annotated[list[str], NoDecode]


def _split_csv(value: object) -> object:
    """把 `a,b,c` 形式的環境變數轉成 list；已經是 list 就原樣回傳。"""
    if isinstance(value, str):
        return [item.strip() for item in value.split(",") if item.strip()]
    return value


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        # 設定不合規則時，錯誤訊息不可以帶出原始的值：裡面可能是密碼或金鑰
        hide_input_in_errors=True,
        env_file=(REPO_ROOT / ".env", BACKEND_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "SMC / ICT AI Trading Research Platform"
    environment: Literal["development", "test", "production"] = "development"
    log_level: str = "INFO"
    api_v1_prefix: str = "/api/v1"

    # ---- PostgreSQL ----
    postgres_host: str = "localhost"
    postgres_port: int = 5433
    postgres_db: str = "smc_ict"
    postgres_user: str = "smc"
    postgres_password: SecretStr = SecretStr("")
    database_url_override: SecretStr | None = Field(default=None, alias="DATABASE_URL")
    db_pool_size: int = 5
    db_max_overflow: int = 10

    # ---- Redis / Celery ----
    # 連線字串可能內含密碼，一律以 SecretStr 保存，避免出現在 repr、日誌或錯誤輸出中
    redis_url: SecretStr = SecretStr("redis://localhost:6380/0")
    celery_broker_url: SecretStr | None = None
    celery_result_backend: SecretStr | None = None

    # ---- API 安全性 ----
    cors_origins: CsvList = ["http://localhost:3000"]
    # 只處理 Host 在這份清單裡的請求（防 DNS rebinding）；`backend` 是 Compose 裡的服務名稱
    allowed_hosts: CsvList = ["localhost", "127.0.0.1", "backend"]
    admin_api_key: SecretStr | None = None
    rate_limit_per_minute: int = 600

    # ---- 交易預設值（策略邏輯不可寫死交易所）----
    default_exchange: str = "okx"
    default_symbols: CsvList = ["BTC-USDT-SWAP", "ETH-USDT-SWAP"]
    default_timeframes: CsvList = ["1m", "5m", "15m", "1H", "4H", "1D"]

    # ---- SMC / ICT 分析 ----
    # 單次分析最多處理幾根 K 線；超過時請縮小時間範圍
    analysis_max_bars: int = Field(default=300_000, ge=1)
    # 單次分析最多可以執行幾秒；超過時會停止並標記為失敗，不留下任何結果
    analysis_time_limit_seconds: int = Field(default=1800, ge=1)

    # ---- 資料集建置 ----
    # 單次建置最多讀取幾根 K 線（所有商品、所有時間框架合計）；超過時請縮小範圍
    dataset_max_bars: int = Field(default=1_500_000, ge=1)
    # 單次建置最多可以執行幾秒；超過時會停止並標記為失敗，不留下任何內容
    dataset_time_limit_seconds: int = Field(default=3600, ge=1)

    # ---- 模型訓練 ----
    # 單次訓練最多可以執行幾秒；超過時會停止並標記為失敗，不留下任何模型
    training_time_limit_seconds: int = Field(default=1800, ge=1)
    # 單次訓練最多讀取幾筆樣本（整個資料集版本，含沒有成交的）
    training_max_samples: int = Field(default=200_000, ge=1)
    # MLflow 追蹤伺服器的網址；沒有設定時不記錄（訓練與模型登錄照常運作）。
    # 網址可能內含帳號密碼，以 SecretStr 保存
    mlflow_tracking_uri: SecretStr | None = None
    mlflow_experiment_name: str = Field(default="smc-ict-training", min_length=1, max_length=200)

    # ---- 回測 ----
    # 單次回測最多讀取幾根 K 線（所有商品、所有時間框架合計）；超過時請縮小範圍
    backtest_max_bars: int = Field(default=1_500_000, ge=1)
    # 單次回測最多可以執行幾秒；超過時會停止並標記為失敗，不留下任何結果
    backtest_time_limit_seconds: int = Field(default=1800, ge=1)
    # 等待中與執行中的回測合計最多幾個；達到上限時不再接受新的回測
    backtest_max_active_jobs: int = Field(default=20, ge=1)

    # ---- 模擬交易 ----
    # 同時進行的模擬交易最多幾個；每個帳戶每次處理都要從頭重算，太多會拖慢其他背景工作
    paper_max_running_sessions: int = Field(default=3, ge=1)
    # 一個模擬交易預設、以及最多可以進行幾天；到期自動停止（每次重算的成本隨時間變長而增加）
    paper_default_session_days: int = Field(default=30, ge=1)
    paper_max_session_days: int = Field(default=90, ge=1)
    # 排程每隔幾秒處理一次所有進行中的模擬交易
    paper_tick_interval_seconds: int = Field(default=60, ge=10)
    # 更新行情時，每個商品的每個時間框架一次最多向資料來源要幾段；落後太多時分幾次補完
    paper_feed_max_pages: int = Field(default=20, ge=1)
    # 一輪處理（所有帳戶）最多可以執行幾秒；超過時由 worker 強制結束，下一輪重新開始
    paper_tick_time_limit_seconds: int = Field(default=600, ge=30)
    # 一個帳戶連續幾次處理失敗（重算或寫入出錯）就標記為 failed，不再佔用名額與 worker 的時間；
    # 行情來源暫時連不上不算失敗。正在停止或已經到期的帳戶最多只再試 3 次
    paper_max_consecutive_failures: int = Field(default=30, ge=1)

    # ---- LLM 與 Agent 審查 ----
    # disabled：不呼叫任何 LLM（預設）。offline：寫死的規則，只供測試與展示，不是 LLM
    llm_provider: Literal["disabled", "offline", "anthropic", "ollama"] = "disabled"
    anthropic_api_key: SecretStr | None = None
    llm_model: str = Field(default="claude-opus-5-6", min_length=1, max_length=100)
    llm_effort: Literal["low", "medium", "high", "xhigh", "max"] = "medium"
    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_model_digest: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    ollama_runtime_version: str | None = Field(default=None, max_length=64)
    ollama_context_tokens: int = Field(default=8192, ge=4096, le=32768)
    ollama_output_tokens: int = Field(default=2048, ge=256, le=4096)
    ollama_tool_rounds: int = Field(default=2, ge=1, le=4)
    ollama_review_evidence: bool = True
    ollama_review_evidence_version: Literal["snapshot-v2", "snapshot-v3", "snapshot-v4"] = (
        "snapshot-v4"
    )
    ollama_multi_agent_context: Literal[
        "native", "bounded-v2", "bounded-v3", "bounded-v4", "bounded-v5", "bounded-v6"
    ] = "bounded-v6"
    ollama_gpu_slot: str = Field(default="gpu0", pattern=r"^[a-zA-Z0-9_-]{1,48}$")
    ollama_queue_size: int = Field(default=8, ge=1, le=64)
    ollama_queue_wait_seconds: int = Field(default=60, ge=1, le=600)
    ollama_recovery_seconds: int = Field(default=15, ge=1, le=60)
    ollama_keep_alive_seconds: int = Field(default=300, ge=1, le=3600)
    ollama_gpu_budget_mib: int = Field(default=12288, ge=1)
    ollama_gpu_headroom_mib: int = Field(default=1024, ge=0)
    ollama_gpu_index: int = Field(default=0, ge=0)
    # 模型訓練資料的截止日（含時區）。這之後的行情才算樣本外；沒有設定時，審查的結果一律不下結論
    llm_knowledge_cutoff: AwareDatetime | None = None
    # 每百萬 token 的價格（USD），用來估計費用。四個都設定才會計算
    llm_price_input: float | None = Field(default=None, ge=0)
    llm_price_output: float | None = Field(default=None, ge=0)
    llm_price_cache_read: float | None = Field(default=None, ge=0)
    llm_price_cache_write: float | None = Field(default=None, ge=0)
    # 一份審查最多幾個 Setup、最多用多少 token：請求裡的上限不可以超過這兩個值
    review_max_setups: int = Field(default=500, ge=1)
    review_max_total_tokens: int = Field(default=20_000_000, ge=1)
    # 一次執行最多幾秒；超過時停下來並標記為失敗，已經完成的審查會保留，重試時接著做
    review_time_limit_seconds: int = Field(default=14_400, ge=60)
    review_max_active_jobs: int = Field(default=2, ge=1)
    # 一次反思最多可以要求多少 token、同時最多幾個
    reflection_max_total_tokens: int = Field(default=300_000, ge=1)
    reflection_max_active_jobs: int = Field(default=2, ge=1)
    # 每隔幾秒檢查一次被旁觀的模擬帳戶有沒有新的 Setup（沒有就不呼叫 LLM）
    observation_interval_seconds: int = Field(default=300, ge=30)
    # 一次 LLM 評估最多可以要求多少 token（同時只能有一份）
    evaluation_max_total_tokens: int = Field(default=5_000_000, ge=1)

    # ---- 監控 ----
    # 每隔幾秒檢查一次模擬交易、行情與策略表現
    monitoring_interval_seconds: int = Field(default=300, ge=60)
    # 模擬交易滿幾筆時檢查一次：平均不是正的就提醒停用
    monitoring_review_trades: int = Field(default=40, ge=20)
    # 主動通知的 webhook（Slack 或 Discord 的網址）。網址本身就是憑證，不可以寫進日誌
    alert_webhook_url: SecretStr | None = None

    # 實盤下單永遠預設關閉；本系統目前沒有任何實盤下單程式碼。
    live_trading_enabled: bool = False

    # ---- 檔案路徑 ----
    data_dir: Path = REPO_ROOT / "data"
    ml_dir: Path = REPO_ROOT / "ml"

    @field_validator(
        "alert_webhook_url",
        "anthropic_api_key",
        "ollama_model_digest",
        "ollama_runtime_version",
        "llm_knowledge_cutoff",
        "llm_price_input",
        "llm_price_output",
        "llm_price_cache_read",
        "llm_price_cache_write",
        mode="before",
    )
    @classmethod
    def _blank_is_unset(cls, value: object) -> object:
        """`.env` 與 Compose 裡留空的選填設定當作沒有設定。"""
        return None if isinstance(value, str) and not value.strip() else value

    @field_validator("ollama_base_url")
    @classmethod
    def _local_ollama_url(cls, value: str) -> str:
        url = urlsplit(value)
        if (
            url.scheme != "http"
            or url.hostname not in {"127.0.0.1", "::1", "localhost", "host.docker.internal"}
            or url.port is None
            or url.username is not None
            or url.path not in {"", "/"}
            or url.query
            or url.fragment
        ):
            raise ValueError("OLLAMA_BASE_URL 必須是本機或 Docker 主機的 HTTP 入口，並包含 port")
        return value.rstrip("/")

    @field_validator("alert_webhook_url")
    @classmethod
    def _webhook_is_https(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None and not value.get_secret_value().startswith("https://"):
            raise ValueError("ALERT_WEBHOOK_URL 必須是 https:// 開頭的網址")
        return value

    @field_validator(
        "cors_origins", "allowed_hosts", "default_symbols", "default_timeframes", mode="before"
    )
    @classmethod
    def _parse_csv(cls, value: object) -> object:
        return _split_csv(value)

    @model_validator(mode="after")
    def _check_paper_session_days(self) -> Self:
        if self.paper_default_session_days > self.paper_max_session_days:
            raise ValueError("PAPER_DEFAULT_SESSION_DAYS 不可以大於 PAPER_MAX_SESSION_DAYS")
        return self

    @property
    def database_url(self) -> str:
        """SQLAlchemy 連線字串（psycopg 3 driver）。

        刻意不是 pydantic 的 computed field：它內含密碼，不可以出現在 repr 或 model_dump。
        """
        if self.database_url_override:
            return self.database_url_override.get_secret_value()
        password = self.postgres_password.get_secret_value()
        return (
            f"postgresql+psycopg://{self.postgres_user}:{password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    @property
    def mlflow_uri(self) -> str | None:
        """追蹤伺服器的網址；沒有設定（或是空字串）時是 `None`。"""
        if self.mlflow_tracking_uri is None:
            return None
        return self.mlflow_tracking_uri.get_secret_value().strip() or None

    @property
    def redis_dsn(self) -> str:
        return self.redis_url.get_secret_value()

    @property
    def broker_url(self) -> str:
        return (self.celery_broker_url or self.redis_url).get_secret_value()

    @property
    def result_backend_url(self) -> str:
        return (self.celery_result_backend or self.redis_url).get_secret_value()


@lru_cache
def get_settings() -> Settings:
    return Settings()
