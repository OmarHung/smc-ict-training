# 示範資料集

這個目錄是一份**離線可用的真實 K 線資料**，用途是：

- 沒有網路、或不想重新下載時，仍然可以把資料匯入資料庫並執行後續流程；
- 作為規則引擎與資料管線測試的固定輸入（結果可重現）；
- 示範 CSV / Parquet 匯入的檔案格式。

## 來源

- 資料來源：OKX 公開市場資料 API（`/api/v5/market/history-candles`），標的 `BTC-USDT-SWAP`。
- 取得方式：2026-12-25 以本系統的同步流程下載到資料庫，再用 `scripts/export_candles.py` 匯出。
- **全部是交易所回傳的原始資料，沒有任何補值、內插或人工產生的 K 線。**
- 只包含已收盤的 K 線；時間一律為 UTC；`1D` 以 UTC 00:00 為界（OKX 的 `1Dutc`）。

## 檔案

| 檔案 | 時間框架 | 區間 `[起, 迄)`（UTC） | 筆數 |
|---|---|---|---|
| `okx_BTC-USDT-SWAP_1D_2024-01-01_2026-12-01.parquet` | 1D | 2024-01-01 ～ 2026-12-01 | 1,065 |
| `okx_BTC-USDT-SWAP_4H_2024-01-01_2026-12-01.parquet` | 4H | 2024-01-01 ～ 2026-12-01 | 6,390 |
| `okx_BTC-USDT-SWAP_1H_2026-01-01_2026-12-01.parquet` | 1H | 2026-01-01 ～ 2026-12-01 | 8,016 |
| `okx_BTC-USDT-SWAP_15m_2026-09-01_2026-12-01.parquet` | 15m | 2026-09-01 ～ 2026-12-01 | 8,736 |
| `okx_BTC-USDT-SWAP_5m_2026-10-01_2026-12-01.parquet` | 5m | 2026-10-01 ～ 2026-12-01 | 17,568 |
| `okx_BTC-USDT-SWAP_1H_2026-11-01_2026-12-01.csv` | 1H | 2026-11-01 ～ 2026-12-01 | 720 |

每個檔案的筆數都等於「區間長度 ÷ 時間框架」，也就是區間內沒有缺漏。
`backend/tests/integration/test_demo_dataset.py` 會在每次測試時重新驗證這一點，並比對檔案的 SHA-256。

## 欄位

| 欄位 | 說明 |
|---|---|
| `open_time` | 開盤時間（UTC）。CSV 為 ISO-8601 字串（結尾 `Z`），Parquet 為帶時區的 datetime |
| `open` / `high` / `low` / `close` | 價格（USDT） |
| `volume` | 成交量，**base asset 數量（BTC）** |
| `volume_contracts` | 成交量，合約張數（1 張 = 0.01 BTC） |
| `quote_volume` | 成交額（USDT） |
| `trade_count` | 成交筆數；OKX 的 K 線不提供，所以是空值 |
| `is_closed` | 是否已收盤（這份資料全部是 `true`） |

## 匯入方式

在 `backend/` 目錄下（需要資料庫已啟動並完成 migration）：

```bash
uv run python -m scripts.import_candles \
  --file ../data/raw/demo/okx_BTC-USDT-SWAP_1H_2026-01-01_2026-12-01.parquet \
  --symbol BTC-USDT-SWAP --timeframe 1H
```

資料庫中已存在且已收盤的 K 線不會被覆寫，所以重複匯入、或在已經從交易所同步過的資料庫上匯入都是安全的。

## SHA-256

```
2ab0768121ebb1dffd4f81cc7685affb0649c27bc89053513c792f7d4184fa75  okx_BTC-USDT-SWAP_1D_2024-01-01_2026-12-01.parquet
a445d79a72b5e3a13a8980ab3b25961949b3e1af941418e859019dbe15c21ac1  okx_BTC-USDT-SWAP_4H_2024-01-01_2026-12-01.parquet
9aec9f855fc51a96d8b0359b21c5f8db1e2b3b036e2622b8ad0eccba46cba94c  okx_BTC-USDT-SWAP_1H_2026-01-01_2026-12-01.parquet
138ca37dad3d1183290db3270b6b9267fc11582ecda9168f778da97152f54fe3  okx_BTC-USDT-SWAP_15m_2026-09-01_2026-12-01.parquet
f282a8edb948b5c1505ffa2902a28a93d2f29f8a7f27aa2a63da68043dec5015  okx_BTC-USDT-SWAP_5m_2026-10-01_2026-12-01.parquet
f9276f4eb7fd9e26cd6be6e92276a5e6885d654bec81dce062bea0a5a152f900  okx_BTC-USDT-SWAP_1H_2026-11-01_2026-12-01.csv
```
