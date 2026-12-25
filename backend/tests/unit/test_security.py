import pytest
from pydantic import SecretStr

from app.core.config import Settings
from app.core.errors import AppError
from app.core.security import ADMIN_ACTOR, is_valid_admin_key, require_admin

pytestmark = pytest.mark.unit


def settings_with_key(key: str | None) -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        postgres_password=SecretStr("pw"),
        admin_api_key=SecretStr(key) if key is not None else None,
    )


@pytest.mark.parametrize(
    ("provided", "expected", "is_valid"),
    [
        ("secret", "secret", True),
        ("wrong", "secret", False),
        (None, "secret", False),
        ("", "secret", False),
        ("secret", None, False),
        ("", "", False),
    ],
)
def test_admin_key_comparison(provided: str | None, expected: str | None, is_valid: bool) -> None:
    assert is_valid_admin_key(provided, expected) is is_valid


def test_require_admin_returns_actor_for_valid_key() -> None:
    assert require_admin(x_api_key="secret", settings=settings_with_key("secret")) == ADMIN_ACTOR


def test_require_admin_rejects_missing_key() -> None:
    with pytest.raises(AppError) as excinfo:
        require_admin(x_api_key=None, settings=settings_with_key("secret"))

    assert excinfo.value.status_code == 401
    assert excinfo.value.code == "UNAUTHORIZED"


def test_require_admin_fails_closed_when_server_key_is_not_configured() -> None:
    with pytest.raises(AppError) as excinfo:
        require_admin(x_api_key="anything", settings=settings_with_key(None))

    assert excinfo.value.status_code == 503
    assert excinfo.value.code == "ADMIN_KEY_NOT_CONFIGURED"
