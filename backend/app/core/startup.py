"""啟動前的設定檢查：缺少必要機密或啟用未支援的功能時，拒絕啟動。"""

from app.core.config import Settings


class StartupValidationError(RuntimeError):
    """設定不符合啟動條件。"""


LIVE_TRADING_REFUSED = "LIVE_TRADING_ENABLED=true：本版本未實作實盤下單，僅支援回測與 Paper Trading"


def refuse_live_trading(settings: Settings) -> None:
    """設定成啟用實盤時拒絕啟動。API、worker、排程都要經過這一關。

    本系統沒有任何實盤下單程式碼；即使設定為 true 也不可能下單，
    直接拒絕啟動可以避免使用者誤以為實盤功能已啟用。
    """
    if settings.live_trading_enabled:
        raise StartupValidationError("設定檢查未通過：" + LIVE_TRADING_REFUSED)


def validate_settings(settings: Settings) -> None:
    problems: list[str] = []

    if settings.live_trading_enabled:
        problems.append(LIVE_TRADING_REFUSED)

    if not settings.database_url_override and not settings.postgres_password.get_secret_value():
        problems.append("未設定 POSTGRES_PASSWORD（或 DATABASE_URL）")

    if settings.environment == "production":
        if settings.admin_api_key is None or not settings.admin_api_key.get_secret_value():
            problems.append("production 環境必須設定 ADMIN_API_KEY")
        if "*" in settings.cors_origins:
            problems.append("production 環境的 CORS_ORIGINS 不可使用萬用字元 *")

    if problems:
        raise StartupValidationError("設定檢查未通過：" + "；".join(problems))
