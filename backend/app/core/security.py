"""API 權限控管。

寫入類與高風險 endpoint 必須帶 `X-API-Key`。金鑰只存在伺服器端環境變數，
前端由 Next.js 的 server-side proxy 代為附加，瀏覽器拿不到。
"""

import secrets

from fastapi import Depends, Header, status

from app.core.config import Settings, get_settings
from app.core.errors import AppError

ADMIN_ACTOR = "admin"


def is_valid_admin_key(provided: str | None, expected: str | None) -> bool:
    """以固定時間比較金鑰，避免 timing attack。未設定金鑰時一律拒絕（fail closed）。"""
    if not provided or not expected:
        return False
    return secrets.compare_digest(provided.encode(), expected.encode())


def require_admin(
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    settings: Settings = Depends(get_settings),
) -> str:
    """FastAPI dependency：驗證管理金鑰，回傳操作者名稱供稽核紀錄使用。"""
    expected = settings.admin_api_key.get_secret_value() if settings.admin_api_key else None
    if not expected:
        raise AppError(
            "ADMIN_KEY_NOT_CONFIGURED",
            "伺服器尚未設定 ADMIN_API_KEY，寫入類操作一律停用",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        )
    if not is_valid_admin_key(x_api_key, expected):
        raise AppError(
            "UNAUTHORIZED", "缺少或無效的 X-API-Key", status_code=status.HTTP_401_UNAUTHORIZED
        )
    return ADMIN_ACTOR
