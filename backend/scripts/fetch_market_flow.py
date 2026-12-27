"""下載並檢查資金與買賣力道的資料；不看型態，也不看型態之後的漲跌。

python -m scripts.fetch_market_flow fetch    # 下載到 data/raw/market_flow（已有的不重抓）
python -m scripts.fetch_market_flow check    # 缺漏、重複、和 OKX 的時間是否對齊
"""

import argparse
import hashlib
from pathlib import Path

import httpx
import numpy as np
import polars as pl

from app.modules.pattern_net_flow.sources import download_all
from app.modules.research.catalog import DEVELOPMENT
from app.services.research_data import load_development

ROOT = Path(__file__).resolve().parents[2]
FOLDER = ROOT / "data" / "raw" / "market_flow"
SYMBOLS = {"BTC-USDT-SWAP": "BTCUSDT", "ETH-USDT-SWAP": "ETHUSDT"}
QUARTER_MS = 900_000
STEPS = {"candles": QUARTER_MS, "premium": QUARTER_MS, "open_interest": 3_600_000}
SHIFTS = range(-4, 5)


def download() -> None:
    FOLDER.mkdir(parents=True, exist_ok=True)
    with httpx.Client(timeout=60) as client:
        for symbol in SYMBOLS.values():
            if (FOLDER / f"{symbol}-open_interest.parquet").exists():
                print(symbol, "已經下載過")
                continue
            for name, frame in download_all(client, symbol).items():
                frame.write_parquet(FOLDER / f"{symbol}-{name}.parquet")
                print(symbol, name, len(frame), flush=True)


def _gaps(name: str, frame: pl.DataFrame) -> str:
    time = frame["time"].to_numpy()
    unique = np.unique(time)
    values = frame.drop("time")
    bad = sum(int((~values[column].is_finite()).sum()) for column in values.columns)
    text = f"{len(time)} 筆、重複 {len(time) - len(unique)}、非數值 {bad}"
    if name in STEPS:
        expected = (unique[-1] - unique[0]) // STEPS[name] + 1
        text += f"、缺 {1 - len(unique) / expected:.3%}、未對齊 {(unique % STEPS[name] != 0).sum()}"
        text += f"、最長中斷 {np.diff(unique).max() / 3_600_000:.1f} 小時"
    first, last = (pl.from_epoch(pl.Series([x]), "ms")[0] for x in (unique[0], unique[-1]))
    return f"{first}～{last}：{text}"


def _alignment(symbol: str, digest: str, candles: pl.DataFrame) -> str:
    """OKX 與 Binance 每 15 分鐘漲跌的相關；時間對齊時應該在位移 0 最高。"""
    bars = load_development(ROOT / "data", symbol, digest)
    okx = pl.DataFrame(
        {
            "time": [int(bar.open_time.timestamp() * 1000) for bar in bars],
            "okx": [bar.close for bar in bars],
        }
    )
    both = okx.join(candles.unique("time"), on="time").sort("time")
    first, second = (np.diff(np.log(both[name].to_numpy())) for name in ("okx", "close"))
    size = len(first) - 2 * len(SHIFTS)
    middle = first[len(SHIFTS) : len(SHIFTS) + size]
    found = {
        k: np.corrcoef(middle, second[len(SHIFTS) + k : len(SHIFTS) + k + size])[0, 1]
        for k in SHIFTS
    }
    best = max(found, key=lambda k: found[k])
    return f"共同 {len(both)} 根；位移 {best} 相關最高 {found[best]:.4f}，位移 1 是 {found[1]:.4f}"


def check() -> None:
    for (symbol, digest), short in zip(DEVELOPMENT.digests, SYMBOLS.values(), strict=True):
        frames = {}
        for name in ("candles", "premium", "funding", "open_interest"):
            path = FOLDER / f"{short}-{name}.parquet"
            frames[name] = pl.read_parquet(path)
            print(f"{short} {name} {hashlib.sha256(path.read_bytes()).hexdigest()}")
            print("  ", _gaps(name, frames[name]))
            print("  ", frames[name].drop("time").describe(percentiles=(0.01, 0.5, 0.99)).rows())
        share = frames["candles"].select(pl.col("taker_buy") / pl.col("volume")).to_series()
        print("   主動買占比範圍", share.min(), share.max(), "沒有成交", int(share.is_nan().sum()))
        print("  ", _alignment(symbol, digest, frames["candles"]))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("fetch", "check"))
    download() if parser.parse_args().action == "fetch" else check()


if __name__ == "__main__":
    main()
