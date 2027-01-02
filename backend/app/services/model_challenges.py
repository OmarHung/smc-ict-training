"""模型比較的建立：哪些模型可以比、重新訓練要用到哪一天的行情。執行見 `model_challenge_run.py`。

重新訓練沿用衛冕者的 Setup 定義、規則、標籤與訓練設定，只把資料的結束時間往後延。
改了其他東西，就分不出差異是來自新行情還是新設定。

API 與 worker 都會用到這個模組，所以這裡不載入任何訓練用的重量級套件。
"""

import uuid
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.jobs import JobStatus
from app.core.timeframes import ensure_utc
from app.models import DatasetVersion, FeatureDataset, MarketCandle, ModelChallenge, ModelRecord
from app.modules.datasets.recipe import DatasetRecipe
from app.modules.datasets.recipe_io import recipe_from_dict
from app.modules.training.challenge_policy import POLICY
from app.repositories.market_data import find_symbol
from app.services.dataset_build import create_dataset_version
from app.services.dataset_source import label_horizon, required_timeframes
from app.services.job_runner import JobKind, fail_interrupted_jobs

RUN_CHALLENGE_TASK = "models.challenge"
_ACTIVE = (JobStatus.PENDING.value, JobStatus.RUNNING.value)
_RANGE_KEYS = frozenset({"start", "end"})


class ModelChallengeError(Exception):
    """可以直接告訴使用者的錯誤（訊息不含內部細節）。"""


class ChallengeConflictError(ModelChallengeError):
    """現在不能建立這個比較。"""


class ModelChallengeNotFoundError(LookupError):
    pass


class ChallengeAlreadyRunningError(RuntimeError):
    """同一個比較正由另一個執行者執行中。"""


CHALLENGE_JOB = JobKind(
    model=ModelChallenge,
    noun="模型比較",
    user_error=ModelChallengeError,
    not_found=ModelChallengeNotFoundError,
    already_running=ChallengeAlreadyRunningError,
    interrupted_message="執行中斷：worker 在比較完成前停止。請重新執行，已經完成的步驟不會重做",
)


# ---- 建立 ----
def _without_range(recipe: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in recipe.items() if key not in _RANGE_KEYS}


def _last_known_close(session: Session, recipe: DatasetRecipe) -> datetime | None:
    """每個標的、每個需要的時間框架都有已收盤 K 線的最晚時刻。"""
    closes: list[datetime] = []
    for name in recipe.symbols:
        symbol = find_symbol(session, recipe.exchange, name)
        for timeframe in required_timeframes(recipe):
            last = symbol and session.scalar(
                select(func.max(MarketCandle.open_time)).where(
                    MarketCandle.symbol_id == symbol.id,
                    MarketCandle.timeframe == timeframe.value,
                    MarketCandle.is_closed.is_(True),
                )
            )
            if not last:
                return None
            closes.append(last + timeframe.delta)
    return min(closes)


def _new_recipe(session: Session, version: DatasetVersion) -> DatasetRecipe:
    """衛冕者的配方，只把結束時間延到「結果已經確定」的最後一天。"""
    try:
        recipe = recipe_from_dict(version.recipe)
    except ValueError as exc:
        raise ChallengeConflictError(f"原本的資料集配方無法再使用：{exc}") from exc
    last = _last_known_close(session, recipe)
    if last is None:
        raise ChallengeConflictError("缺少重新訓練需要的 K 線，請先同步市場資料")
    end = (last - label_horizon(recipe)).replace(hour=0, minute=0, second=0, microsecond=0)
    earliest = ensure_utc(version.range_end) + timedelta(days=POLICY.min_new_days)
    if end < earliest:
        raise ChallengeConflictError(
            f"新行情還不夠：結果已經確定的資料到 {end.date()}，"
            f"至少要到 {earliest.date()}（比原本多 {POLICY.min_new_days} 天）"
        )
    try:
        return replace(recipe, end=end)
    except ValueError as exc:
        raise ChallengeConflictError(str(exc)) from exc


def _check_challenger(
    session: Session, champion: ModelRecord, version: DatasetVersion, challenger: ModelRecord
) -> None:
    other = session.get_one(DatasetVersion, challenger.dataset_version_id)
    if challenger.id == champion.id:
        raise ChallengeConflictError("不能拿模型和自己比較")
    if challenger.task != champion.task:
        raise ChallengeConflictError("兩個模型的種類不同，不能比較")
    if _without_range(other.recipe) != _without_range(version.recipe):
        raise ChallengeConflictError(
            "兩個模型的 Setup 定義、規則、標籤或商品不同，答的不是同一個問題，不能比較"
        )
    if other.range_end <= version.range_end:
        raise ChallengeConflictError("挑戰者的資料沒有比衛冕者新，沒有兩者都沒看過的行情可以比較")
    stmt = select(ModelChallenge.id).where(
        ModelChallenge.champion_id == champion.id, ModelChallenge.challenger_id == challenger.id
    )
    if session.scalar(stmt) is not None:
        raise ChallengeConflictError("這兩個模型已經比較過；同樣的比較只做一次")


def create_challenge(
    session: Session,
    champion_id: uuid.UUID,
    *,
    challenger_id: uuid.UUID | None,
    requested_by: str,
) -> ModelChallenge:
    """建立一個比較。沒有指定挑戰者時，同時建立要用較新行情建置的資料集版本。"""
    champion = session.get(ModelRecord, champion_id, with_for_update=True)
    if champion is None:
        raise ModelChallengeNotFoundError(f"找不到模型 {champion_id}")
    stmt = select(ModelChallenge.id).where(
        ModelChallenge.champion_id == champion_id, ModelChallenge.status.in_(_ACTIVE)
    )
    if session.scalar(stmt) is not None:
        raise ChallengeConflictError("這個模型已經有一個比較在進行，請等它完成")
    version = session.get_one(DatasetVersion, champion.dataset_version_id)
    record = ModelChallenge(
        id=uuid.uuid4(),
        status=JobStatus.PENDING.value,
        attempts=0,
        champion_id=champion_id,
        challenger_id=challenger_id,
        policy=POLICY.to_dict(),
        requested_by=requested_by,
    )
    if challenger_id is None:
        dataset = session.get_one(FeatureDataset, version.dataset_id)
        built = create_dataset_version(
            session,
            name=dataset.name,
            description=None,
            recipe=_new_recipe(session, version),
            requested_by=requested_by,
        )
        record.dataset_version_id = built.id
    else:
        challenger = session.get(ModelRecord, challenger_id)
        if challenger is None:
            raise ModelChallengeNotFoundError(f"找不到模型 {challenger_id}")
        _check_challenger(session, champion, version, challenger)
    session.add(record)
    session.flush()
    return record


def fail_interrupted_challenges(session: Session) -> list[uuid.UUID]:
    return fail_interrupted_jobs(session, CHALLENGE_JOB)
