"""研究用的 15 分鐘 K 線：固定的本機檔案，以內容的雜湊確認沒有變過。

開發資料與封存資料分成兩個目錄、兩個函式。實驗只會呼叫 `load_development`；
`load_holdout` 只有開封的工作會呼叫。
"""

import hashlib
from datetime import datetime
from pathlib import Path

import polars as pl

from app.core.timeframes import Timeframe
from app.modules.smc.types import Bar

PATH_TIMEFRAME = Timeframe.M15
COLUMNS = ("open_time", "open", "high", "low", "close", "volume")
_FOLDER = Path("raw") / "pattern_study"
_HOLDOUT_FOLDER = _FOLDER / "holdout"


class ResearchDataError(Exception):
    """研究資料不能用。訊息可以直接告訴使用者。"""


def development_file(data_dir: Path, symbol: str) -> Path:
    return data_dir / _FOLDER / f"{symbol}.parquet"


def holdout_file(data_dir: Path, symbol: str) -> Path:
    return data_dir / _HOLDOUT_FOLDER / f"{symbol}.parquet"


def content_digest(frame: pl.DataFrame) -> str:
    """K 線內容的雜湊；與檔案格式、壓縮方式無關。"""
    digest = hashlib.sha256()
    digest.update(frame["open_time"].dt.epoch("ms").to_numpy().astype("<i8").tobytes())
    for name in COLUMNS[1:]:
        digest.update(frame[name].to_numpy().astype("<f8").tobytes())
    return digest.hexdigest()


def _load(path: Path, expected_digest: str) -> list[Bar]:
    if not path.is_file():
        raise ResearchDataError(
            f"找不到研究資料 {path.name}：請先依 RESEARCH_LAB.md「準備資料」下載"
        )
    try:
        frame = pl.read_parquet(path, columns=list(COLUMNS))
    except (OSError, pl.exceptions.PolarsError) as exc:
        raise ResearchDataError(f"研究資料 {path.name} 讀不出來") from exc
    if content_digest(frame) != expected_digest:
        raise ResearchDataError(
            f"研究資料 {path.name} 的內容和登記的版本不同：結果會無法比較，所以不執行"
        )
    return [_bar(row) for row in frame.iter_rows()]


def _bar(row: tuple[datetime, float, float, float, float, float]) -> Bar:
    return Bar(row[0], row[0] + PATH_TIMEFRAME.delta, *row[1:])


def load_development(data_dir: Path, symbol: str, expected_digest: str) -> list[Bar]:
    return _load(development_file(data_dir, symbol), expected_digest)


def load_holdout(data_dir: Path, symbol: str, expected_digest: str) -> list[Bar]:
    return _load(holdout_file(data_dir, symbol), expected_digest)
