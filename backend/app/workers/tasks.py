"""Celery 工作定義。各階段的背景工作會陸續加入這個套件。"""

from datetime import UTC, datetime

from app.workers.celery_app import celery_app


@celery_app.task(name="system.ping")
def ping() -> dict[str, str]:
    """確認 worker 可以接收並執行工作。"""
    return {"status": "ok", "timestamp": datetime.now(UTC).isoformat()}
