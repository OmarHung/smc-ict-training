"""命令列工具共用的參數解析。"""

import argparse
from datetime import datetime

from app.core.timeframes import ensure_utc


def aware_datetime(text: str) -> datetime:
    """帶時區的 ISO-8601 時間；沒有時區資訊時拒絕，不自行假設。"""
    try:
        return ensure_utc(datetime.fromisoformat(text))
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            f"{text!r} 不是帶時區的 ISO-8601 時間（例如 2026-11-01T00:00:00Z）"
        ) from exc
