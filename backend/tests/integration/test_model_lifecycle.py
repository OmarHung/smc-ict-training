"""模型的替換：重新訓練、新舊比較、通過才能替換、回復（真實的測試資料庫）。"""

import contextlib
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.jobs import JobStatus
from app.models import (
    AuditLog,
    DatasetVersion,
    MarketCandle,
    ModelActivation,
    ModelArtifact,
    ModelChallenge,
    ModelRecord,
    TradingSymbol,
)
from app.modules.datasets.recipe_io import recipe_from_dict
from app.repositories.market_data import find_symbol
from app.services import model_challenge_run, model_challenges
from app.services.dataset_build import DatasetBuildError
from app.services.dataset_source import required_timeframes
from app.services.model_challenge_run import STOPPED_MESSAGE, ChallengeLimits, run_challenge
from app.services.model_challenges import ModelChallengeError, fail_interrupted_challenges
from app.services.monitoring_checks import check_model_retraining
from tests.fixtures.dataset_db import make_recipe, store_series
from tests.fixtures.training import T0, make_samples
from tests.fixtures.training_db import REGRESSOR_SPEC, store_dataset
from tests.integration.test_model_api import ADMIN, MODELS, activate, get_model, train
from tests.integration.test_training_api import store

pytestmark = pytest.mark.integration

LIMITS = ChallengeLimits(1_000_000, 10_000, 3600.0, 3600.0)
OLD, NEW = 1400, 3000
RECIPE = {
    "exchange": "okx",
    "symbols": ["BTC-USDT-SWAP", "ETH-USDT-SWAP"],
    "start": T0.isoformat(),
    "end": (T0 + timedelta(hours=OLD)).isoformat(),
    "definitions": ["sweep_mss_fvg_15m"],
}


class SoftLimit(Exception):
    """假的「時間到了」訊號。"""


@pytest_asyncio.fixture
async def champion(api_client: AsyncClient, async_db: AsyncSession, settings: Settings) -> Any:
    """訊號很弱的舊行情訓練出來的模型：通過啟用檢查，但有進步的空間。"""
    old = await store(async_db, settings, make_samples(OLD, signal=0.7, seed=1), name="old-set")
    return await train(api_client, async_db, old)


@pytest_asyncio.fixture
async def challenger(api_client: AsyncClient, async_db: AsyncSession, settings: Settings) -> Any:
    """資料比較新的模型；新行情的訊號比較強。"""
    new = await store(async_db, settings, make_samples(NEW, signal=2.5), name="new-set")
    return await train(api_client, async_db, new)


async def request(api_client: AsyncClient, model_id: str, **payload: Any) -> Any:
    return await api_client.post(f"{MODELS}/{model_id}/challenges", json=payload, headers=ADMIN)


async def execute(async_db: AsyncSession, challenge_id: str, **options: Any) -> None:
    def work(session: Session) -> None:
        with contextlib.suppress(ModelChallengeError):
            run_challenge(session, uuid.UUID(challenge_id), limits=LIMITS, **options)

    await async_db.run_sync(work)
    await async_db.commit()


async def challenges(api_client: AsyncClient, model_id: str) -> list[dict[str, Any]]:
    response = await api_client.get(f"{MODELS}/{model_id}/challenges")
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def compared(
    api_client: AsyncClient, async_db: AsyncSession, champion: Any, challenger: Any
) -> dict[str, Any]:
    created = await request(api_client, champion["id"], challenger_id=challenger["id"])
    assert created.status_code == 202, created.text
    await execute(async_db, created.json()["data"]["id"])
    return (await challenges(api_client, champion["id"]))[0]


async def refused(response: Any, code: str) -> str:
    assert response.status_code == 409, response.text
    assert response.json()["error"]["code"] == code
    message: str = response.json()["error"]["message"]
    return message


class TestComparison:
    async def test_both_models_are_judged_on_data_neither_has_seen(
        self, api_client: AsyncClient, async_db: AsyncSession, champion: Any, challenger: Any
    ) -> None:
        result = await compared(api_client, async_db, champion, challenger)

        assert result["status"] == "succeeded", result["error_message"]
        assert result["passed"] is True
        assert result["is_retraining"] is False
        report = result["report"]
        until = T0 + timedelta(hours=OLD)
        assert datetime.fromisoformat(report["first_at"]) >= until
        assert report["samples"] == NEW * 0.15
        assert report["attempt"] == 1
        # 比較通過不會啟用任何模型
        assert (await get_model(api_client, challenger["id"]))["is_active"] is False
        assert await challenges(api_client, challenger["id"]) == [result]

    async def test_a_newer_model_that_is_not_better_does_not_pass(
        self, api_client: AsyncClient, async_db: AsyncSession, champion: Any, settings: Settings
    ) -> None:
        same = await store(
            async_db, settings, make_samples(NEW, signal=0.7, seed=3), name="same-set"
        )
        rival = await train(api_client, async_db, same)

        result = await compared(api_client, async_db, champion, rival)

        assert result["passed"] is False
        await activate(api_client, champion["id"])
        await refused(await activate(api_client, rival["id"]), "MODEL_COMPARISON_REQUIRED")

    async def test_pointless_comparisons_are_refused(
        self, api_client: AsyncClient, async_db: AsyncSession, champion: Any, challenger: Any
    ) -> None:
        async def message(first: Any, second: Any) -> str:
            response = await request(api_client, first["id"], challenger_id=second["id"])
            return await refused(response, "MODEL_CHALLENGE_CONFLICT")

        assert "自己" in await message(champion, champion)
        assert "沒有比衛冕者新" in await message(challenger, champion)
        regression = await train(
            api_client, async_db, challenger["dataset"]["id"], name="r", spec=REGRESSOR_SPEC
        )
        assert "種類不同" in await message(champion, regression)
        created = await request(api_client, champion["id"], challenger_id=challenger["id"])
        assert "已經有一個比較在進行" in await message(champion, challenger)
        await execute(async_db, created.json()["data"]["id"])
        assert "已經比較過" in await message(champion, challenger)
        await async_db.execute(
            update(DatasetVersion)
            .where(DatasetVersion.id == uuid.UUID(challenger["dataset"]["id"]))
            .values(recipe={"definitions": ["other"]})
        )
        await async_db.commit()
        assert "不是同一個問題" in await message(champion, challenger)

    async def test_unknown_models_and_missing_key_are_refused(
        self, api_client: AsyncClient, champion: Any
    ) -> None:
        unknown = str(uuid.uuid4())

        assert (await request(api_client, unknown)).status_code == 404
        response = await request(api_client, champion["id"], challenger_id=unknown)
        assert response.status_code == 404
        assert (await api_client.get(f"{MODELS}/{unknown}/challenges")).status_code == 404
        retry = await api_client.post(f"{MODELS}/challenges/{unknown}/retry", headers=ADMIN)
        assert retry.status_code == 404
        no_key = await api_client.post(f"{MODELS}/{champion['id']}/challenges", json={})
        assert no_key.status_code == 401

    async def test_broken_model_file_fails_with_a_reason_and_can_be_retried(
        self, api_client: AsyncClient, async_db: AsyncSession, champion: Any, challenger: Any
    ) -> None:
        key = uuid.UUID(champion["id"])
        artifact = await async_db.get_one(ModelArtifact, key)
        original = artifact.content
        artifact.content = b"broken"
        await async_db.commit()

        failed = await compared(api_client, async_db, champion, challenger)

        assert failed["status"] == "failed"
        assert "無法載入" in failed["error_message"]
        artifact.content = original
        await async_db.commit()
        url = f"{MODELS}/challenges/{failed['id']}/retry"
        assert (await api_client.post(url, headers=ADMIN)).status_code == 202
        await execute(async_db, failed["id"])
        assert (await challenges(api_client, champion["id"]))[0]["passed"] is True
        await refused(await api_client.post(url, headers=ADMIN), "MODEL_CHALLENGE_CONFLICT")

    async def test_running_out_of_time_is_reported(
        self,
        api_client: AsyncClient,
        async_db: AsyncSession,
        champion: Any,
        challenger: Any,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        def too_slow(*args: Any, **options: Any) -> None:
            raise SoftLimit

        monkeypatch.setattr(model_challenge_run, "compare", too_slow)
        created = await request(api_client, champion["id"], challenger_id=challenger["id"])
        await execute(async_db, created.json()["data"]["id"], stop_errors=(SoftLimit,))

        (result,) = await challenges(api_client, champion["id"])
        assert result["error_message"] == STOPPED_MESSAGE
        assert result["stage"] == "comparing"

    async def test_features_the_old_model_needs_must_still_exist(
        self, api_client: AsyncClient, async_db: AsyncSession, champion: Any, challenger: Any
    ) -> None:
        await async_db.execute(
            update(ModelRecord)
            .where(ModelRecord.id == uuid.UUID(champion["id"]))
            .values(feature_names=["gone"])
        )
        await async_db.commit()

        result = await compared(api_client, async_db, champion, challenger)

        assert "缺少衛冕者需要的 1 個特徵" in result["error_message"]


class TestReplacementAndRollback:
    @pytest_asyncio.fixture
    async def replaced(
        self, api_client: AsyncClient, async_db: AsyncSession, champion: Any, challenger: Any
    ) -> None:
        """衛冕者使用中 → 比較通過 → 換成挑戰者。"""
        await activate(api_client, champion["id"])
        await compared(api_client, async_db, champion, challenger)
        response = await activate(api_client, challenger["id"])
        assert response.status_code == 200, response.text
        assert response.json()["data"]["rollback_target"]["id"] == champion["id"]

    async def rollback(self, api_client: AsyncClient, model_id: str) -> Any:
        return await api_client.post(f"{MODELS}/{model_id}/rollback", headers=ADMIN)

    async def test_passing_model_replaces_and_can_be_rolled_back_once(
        self,
        api_client: AsyncClient,
        async_db: AsyncSession,
        champion: Any,
        challenger: Any,
        replaced: None,
    ) -> None:
        assert (await get_model(api_client, champion["id"]))["is_active"] is False

        response = await self.rollback(api_client, challenger["id"])

        assert response.status_code == 200, response.text
        restored = response.json()["data"]
        assert (restored["id"], restored["is_active"]) == (champion["id"], True)
        assert restored["rollback_target"] is None
        assert (await get_model(api_client, challenger["id"]))["is_active"] is False
        rows = (await async_db.scalars(select(ModelActivation).order_by(ModelActivation.id))).all()
        assert [row.action for row in rows] == ["activate", "activate", "rollback"]
        assert rows[1].challenge_id is not None
        audit = select(AuditLog).where(AuditLog.action == "model.rollback")
        assert (await async_db.scalars(audit)).one().target_id == champion["id"]
        # 換回來之後沒有更早的模型；被換下來的也不能直接再換回去
        await refused(await self.rollback(api_client, champion["id"]), "NO_PREVIOUS_MODEL")
        again = await refused(
            await activate(api_client, challenger["id"]), "MODEL_COMPARISON_REQUIRED"
        )
        assert "曾經被換回" in again

    async def test_rollback_refuses_a_previous_model_that_no_longer_works(
        self,
        api_client: AsyncClient,
        async_db: AsyncSession,
        champion: Any,
        challenger: Any,
        replaced: None,
    ) -> None:
        artifact = await async_db.get_one(ModelArtifact, uuid.UUID(champion["id"]))
        artifact.content = b"broken"
        await async_db.commit()

        await refused(await self.rollback(api_client, challenger["id"]), "MODEL_GATES_FAILED")

        assert (await get_model(api_client, challenger["id"]))["is_active"] is True

    async def test_only_the_model_in_use_can_be_rolled_back(
        self, api_client: AsyncClient, champion: Any
    ) -> None:
        await refused(await self.rollback(api_client, champion["id"]), "MODEL_NOT_ACTIVE")
        response = await api_client.post(f"{MODELS}/{champion['id']}/rollback")
        assert response.status_code == 401


class TestRetraining:
    @pytest_asyncio.fixture
    async def retrainable(self, async_db: AsyncSession, champion: Any) -> Any:
        """衛冕者的資料集換成真正可以還原的配方。"""
        await async_db.execute(
            update(DatasetVersion)
            .where(DatasetVersion.id == uuid.UUID(champion["dataset"]["id"]))
            .values(recipe=recipe_from_dict(RECIPE).to_dict(), range_end=T0 + timedelta(hours=OLD))
        )
        await async_db.commit()
        return champion

    async def candles(self, async_db: AsyncSession, until: datetime) -> None:
        recipe = recipe_from_dict(RECIPE)
        symbols = await async_db.scalars(
            select(TradingSymbol.id).where(TradingSymbol.symbol.in_(recipe.symbols))
        )
        rows = [
            {
                "symbol_id": symbol,
                "timeframe": timeframe.value,
                "open_time": until - timeframe.delta,
                "close_time": until,
                **dict.fromkeys(("open", "high", "low", "close", "volume"), 100.0),
                "is_closed": True,
                "source": "test",
            }
            for symbol in symbols
            for timeframe in required_timeframes(recipe)
        ]
        await async_db.execute(insert(MarketCandle), rows)
        await async_db.commit()

    @pytest.fixture
    def built(self, settings: Settings, monkeypatch: pytest.MonkeyPatch) -> Iterator[list[int]]:
        """以合成樣本代替真正的資料集建置；第一次失敗，第二次成功。"""
        calls: list[int] = []

        def build(session: Session, version_id: uuid.UUID, **options: Any) -> DatasetVersion:
            calls.append(1)
            version = session.get_one(DatasetVersion, version_id)
            if len(calls) == 1:
                version.status = JobStatus.FAILED.value
                session.commit()
                raise DatasetBuildError("K 線不足")
            assert version.status == JobStatus.PENDING.value  # 失敗的那一步有重新打開
            samples = make_samples(NEW, signal=2.5)
            donor = store_dataset(session, settings, samples, name="donor")
            donor.recipe = version.recipe
            session.get_one(
                ModelChallenge,
                session.scalars(
                    select(ModelChallenge.id).where(ModelChallenge.dataset_version_id == version_id)
                ).one(),
            ).dataset_version_id = donor.id
            session.commit()
            return donor

        monkeypatch.setattr(model_challenge_run, "build_dataset", build)
        yield calls

    async def test_retrains_on_newer_data_then_compares(
        self,
        api_client: AsyncClient,
        async_db: AsyncSession,
        retrainable: Any,
        built: list[int],
    ) -> None:
        await self.candles(async_db, T0 + timedelta(days=200))

        created = await request(api_client, retrainable["id"])

        assert created.status_code == 202, created.text
        record = created.json()["data"]
        assert record["is_retraining"] is True
        assert record["challenger"] is None
        until = datetime.fromisoformat(record["data_until"])
        # 最後一段的結果還沒確定，不拿來訓練
        assert T0 + timedelta(hours=OLD) < until < T0 + timedelta(days=200)
        busy = await refused(
            await request(api_client, retrainable["id"]), "MODEL_CHALLENGE_CONFLICT"
        )
        assert "已經有一個比較在進行" in busy
        await execute(async_db, record["id"])
        (failed,) = await challenges(api_client, retrainable["id"])
        assert (failed["status"], failed["stage"]) == ("failed", "building")
        assert failed["error_message"] == "K 線不足"

        retry = f"{MODELS}/challenges/{record['id']}/retry"
        assert (await api_client.post(retry, headers=ADMIN)).status_code == 202
        await execute(async_db, record["id"])

        (done,) = await challenges(api_client, retrainable["id"])
        assert done["status"] == "succeeded", done["error_message"]
        assert done["passed"] is True
        assert (done["challenger"]["name"], done["challenger"]["version"]) == ("tp-model", 2)
        newer = await get_model(api_client, done["challenger"]["id"])
        assert newer["spec"] == retrainable["spec"]
        assert newer["is_active"] is False

    async def test_needs_enough_new_data(
        self, api_client: AsyncClient, async_db: AsyncSession, retrainable: Any
    ) -> None:
        response = await request(api_client, retrainable["id"])
        assert "缺少" in await refused(response, "MODEL_CHALLENGE_CONFLICT")

        await self.candles(async_db, T0 + timedelta(hours=OLD) + timedelta(days=20))
        response = await request(api_client, retrainable["id"])
        assert "新行情還不夠" in await refused(response, "MODEL_CHALLENGE_CONFLICT")

    async def test_an_outdated_recipe_cannot_be_reused(
        self, api_client: AsyncClient, champion: Any
    ) -> None:
        response = await request(api_client, champion["id"])

        assert "配方無法再使用" in await refused(response, "MODEL_CHALLENGE_CONFLICT")


async def test_reminds_when_the_model_in_use_is_old_and_was_not_compared(
    api_client: AsyncClient,
    async_db: AsyncSession,
    champion: Any,
    challenger: Any,
    settings: Settings,
) -> None:
    later = T0 + timedelta(hours=OLD) + timedelta(days=120)

    def findings(now: datetime) -> Any:
        return async_db.run_sync(lambda session: check_model_retraining(session, settings, now))

    assert (await findings(later)).subject_count == 0  # 沒有使用中的模型
    await activate(api_client, champion["id"])
    (due,) = (await findings(later)).findings
    assert due.code == "model_retraining_due"
    assert (await findings(later - timedelta(days=60))).findings == []
    await compared(api_client, async_db, champion, challenger)
    await async_db.execute(update(ModelChallenge).values(created_at=later - timedelta(days=5)))
    assert (await findings(later)).findings == []


async def test_interrupted_comparison_is_marked_as_failed(
    api_client: AsyncClient, async_db: AsyncSession, champion: Any, challenger: Any
) -> None:
    await request(api_client, champion["id"], challenger_id=challenger["id"])
    await async_db.execute(
        update(ModelChallenge).values(status="running", started_at=datetime.now(UTC))
    )
    await async_db.commit()

    assert len(await async_db.run_sync(fail_interrupted_challenges)) == 1

    (result,) = await challenges(api_client, champion["id"])
    assert result["status"] == "failed"
    assert model_challenges.CHALLENGE_JOB.interrupted_message == result["error_message"]


async def test_the_new_dataset_is_really_built_from_stored_candles(
    api_client: AsyncClient, async_db: AsyncSession, champion: Any, settings: Settings
) -> None:
    """不替換任何步驟：真的從 K 線建出資料集；合成行情的 Setup 太少，所以停在訓練。"""
    recipe = make_recipe()

    def arrange(session: Session) -> None:
        symbol = find_symbol(session, settings.default_exchange, recipe.symbols[0])
        assert symbol is not None
        store_series(session, symbol.id)
        version = session.get_one(DatasetVersion, uuid.UUID(champion["dataset"]["id"]))
        version.recipe = recipe.to_dict()
        version.range_end = recipe.start - timedelta(days=60)
        version.range_start = version.range_end - timedelta(days=1)
        session.commit()

    await async_db.run_sync(arrange)
    created = await request(api_client, champion["id"])
    assert created.status_code == 202, created.text

    await execute(async_db, created.json()["data"]["id"])

    (record,) = await challenges(api_client, champion["id"])
    assert (record["status"], record["stage"]) == ("failed", "training"), record
    built = (
        await async_db.scalars(
            select(DatasetVersion).where(DatasetVersion.recipe_fingerprint != "f" * 16)
        )
    ).one()
    assert built.status == JobStatus.SUCCEEDED.value
    assert built.range_end.isoformat() == record["data_until"].replace("Z", "+00:00")
