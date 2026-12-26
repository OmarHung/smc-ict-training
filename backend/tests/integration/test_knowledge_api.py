"""知識庫的治理：匯入 → 核准 → 檢索 → 撤回，以及種子腳本。"""

import uuid
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import REPO_ROOT
from app.models import AuditLog
from app.services.knowledge import KnowledgeError, ingest_source, load_index
from scripts.seed_knowledge import DOCUMENTS, definitions_only, draft_of
from tests.conftest import TEST_ADMIN_KEY

pytestmark = pytest.mark.integration
ADMIN = {"X-API-Key": TEST_ADMIN_KEY}
SOURCES = "/api/v1/knowledge/sources"
SEARCH = "/api/v1/knowledge/search"


def payload(**changes: Any) -> dict[str, Any]:
    return {
        "slug": "rules",
        "version": "1",
        "title": "規則",
        "author": "team",
        "license": "internal",
        "permitted_uses": ["retrieval"],
        "temporal_policy": "static_definition",
        "available_at": "2025-01-01T00:00:00Z",
        "content": "# Displacement\n\nDisplacement 是實體明顯大於 ATR 的 K 線。",
        **changes,
    }


async def ingest(api_client: AsyncClient, **changes: Any) -> dict[str, Any]:
    response = await api_client.post(SOURCES, json=payload(**changes), headers=ADMIN)
    assert response.status_code == 201, response.text
    return response.json()["data"]


async def found(api_client: AsyncClient, **params: Any) -> list[str]:
    response = await api_client.get(SEARCH, params={"q": "displacement", **params})
    assert response.status_code == 200, response.text
    return [item["chunk_id"] for item in response.json()["data"]]


async def test_only_approved_sources_are_searchable(
    api_client: AsyncClient, async_db: AsyncSession
) -> None:
    source = await ingest(api_client)
    assert source["status"] == "pending"
    assert await found(api_client) == []

    approved = await api_client.post(f"{SOURCES}/{source['id']}/approve", headers=ADMIN)
    assert approved.json()["data"]["reviewed_by"] is not None
    assert await found(api_client) == ["rules@1#0"]

    revoked = await api_client.post(f"{SOURCES}/{source['id']}/revoke", headers=ADMIN)
    assert revoked.json()["data"]["status"] == "revoked"
    assert await found(api_client) == []
    detail = (await api_client.get(f"{SOURCES}/{source['id']}")).json()["data"]
    assert [chunk["chunk_key"] for chunk in detail["chunks"]] == ["rules@1#0"]
    actions = await async_db.scalars(
        select(AuditLog.action).where(AuditLog.action.like("knowledge.%")).order_by(AuditLog.id)
    )
    assert list(actions) == [f"knowledge.source.{x}" for x in ("ingest", "approve", "revoke")]


async def test_dated_source_is_hidden_before_it_existed(api_client: AsyncClient) -> None:
    source = await ingest(api_client, temporal_policy="dated")
    await api_client.post(f"{SOURCES}/{source['id']}/approve", headers=ADMIN)

    assert await found(api_client, as_of="2024-12-31T00:00:00Z") == []
    assert await found(api_client, as_of="2025-01-02T00:00:00Z") == ["rules@1#0"]


async def test_training_only_source_is_not_retrieved(api_client: AsyncClient) -> None:
    source = await ingest(api_client, permitted_uses=["training"])
    await api_client.post(f"{SOURCES}/{source['id']}/approve", headers=ADMIN)
    assert await found(api_client) == []


async def test_conflicts_and_missing_sources(api_client: AsyncClient) -> None:
    source = await ingest(api_client)
    again = await api_client.post(SOURCES, json=payload(), headers=ADMIN)
    missing = await api_client.post(f"{SOURCES}/{uuid.uuid4()}/approve", headers=ADMIN)
    unknown = await api_client.get(f"{SOURCES}/{uuid.uuid4()}")
    await api_client.post(f"{SOURCES}/{source['id']}/revoke", headers=ADMIN)
    revived = await api_client.post(f"{SOURCES}/{source['id']}/approve", headers=ADMIN)
    twice = await api_client.post(f"{SOURCES}/{source['id']}/revoke", headers=ADMIN)

    assert [r.status_code for r in (again, missing, unknown, revived, twice)] == [
        409,
        404,
        404,
        409,
        409,
    ]
    assert len((await api_client.get(SOURCES)).json()["data"]) == 1


@pytest.mark.parametrize(
    "changes",
    [
        {"slug": "Bad Slug"},
        {"permitted_uses": []},
        {"permitted_uses": ["resale"]},
        {"temporal_policy": "forever"},
        {"available_at": "2025-01-01T00:00:00"},
        {"content": ""},
        {"extra": 1},
    ],
)
async def test_invalid_requests(
    api_client: AsyncClient, migrated_database: str, changes: dict[str, Any]
) -> None:
    response = await api_client.post(SOURCES, json=payload(**changes), headers=ADMIN)
    assert response.status_code == 422


async def test_writes_need_the_admin_key(api_client: AsyncClient) -> None:
    for path in (SOURCES, f"{SOURCES}/{uuid.uuid4()}/approve", f"{SOURCES}/{uuid.uuid4()}/revoke"):
        assert (await api_client.post(path, json=payload())).status_code == 401


async def test_project_documents_import_without_results(async_db: AsyncSession) -> None:
    drafts = [draft_of(document, REPO_ROOT) for document in DOCUMENTS]
    for draft in drafts:
        await async_db.run_sync(lambda session, d=draft: ingest_source(session, d, actor="t"))
        with pytest.raises(KnowledgeError, match="已經匯入過"):
            await async_db.run_sync(lambda session, d=draft: ingest_source(session, d, actor="t"))

    assert "## 7. 真實資料上的觀察" not in drafts[1].content
    assert "## 8. 新增一個模型" in drafts[1].content
    assert len(await async_db.run_sync(load_index)) == 0  # 還沒核准


def test_result_sections_are_dropped_with_their_children() -> None:
    text = "# A\nkeep\n## 觀察\nx\n### child\ny\n## B\nkeep2"
    assert definitions_only(text) == "# A\nkeep\n## B\nkeep2"
