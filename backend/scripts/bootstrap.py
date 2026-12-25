"""建立初始參考資料。用法：`python -m scripts.bootstrap`（需先執行 `alembic upgrade head`）。"""

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.database.session import session_scope
from app.services.bootstrap import ensure_reference_data


def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level)
    with session_scope() as session:
        ensure_reference_data(session, settings)


if __name__ == "__main__":
    main()
