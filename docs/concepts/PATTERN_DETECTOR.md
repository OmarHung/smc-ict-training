# 從 OHLCV 辨識 FVG 與 Order Block

版本 `1.0.0`。模型在每根 1H K 線收盤時，讀入同一商品最近 128 根已收盤 OHLCV，輸出多方／空方 FVG 及多方／空方 Order Block 四個分數。同一根可以同時成立多種型態。輸出描述型態確認的時間與方向，價格區域的上下緣與原始 Order Block K 線位置仍由規則引擎提供。

標籤使用系統預設 SMC 規則引擎的 `zone_created`。FVG 的標籤在第三根收盤，Order Block 的標籤在結構突破那根收盤，並採用預設的 Displacement 條件。模型輸入只有 OHLCV，每個視窗獨立做價格尺度及成交量正規化。型態旗標、BOS、CHoCH 和 Displacement 只用在規則產生標籤的流程。

## 資料與驗證

使用有內容雜湊的 OKX BTC／ETH USDT 永續合約開發 Parquet，從 15m 合成完整 1H。出現缺口時重新暖機，兩個商品的視窗各自取樣。已跨區間的輸入視窗排除，保證驗證與測試的 128 根均在各自區間內。這段行情曾用於專案的其他研究。本次的 2026 年資料保留給這版辨識模型的時間測試。標籤沒有使用之後的價格或交易結果。

| 用途 | UTC 區間 | K 線樣本 | 多／空 FVG | 多／空 Order Block |
|---|---|---:|---:|---:|
| 訓練 | 2020-03-01 至 2025-01-01 前 | 84,562 | 7,580／6,789 | 1,147／1,108 |
| 選權重與門檻 | 2025 年 | 17,266 | 1,639／1,530 | 207／251 |
| 測試 | 2026-01-01 至 2026-12-26 前 | 16,978 | 1,551／1,567 | 205／229 |

以 12,532 個參數的一維卷積模型訓練。FVG 使用最近三根的原始欄位，Order Block 另看完整視窗的卷積表示。以驗證集的四類平均 AP 選權重，再分別用驗證集最大 F1 選門檻。結果的分數適用於辨識門檻，尚未校準成機率。

## 2026 年測試結果

下表按型態合併多空，逐方向與逐商品的結果保存在報告。

| 型態 | 標籤數 | 精確率 | 召回率 | F1 | AP |
|---|---:|---:|---:|---:|---:|
| FVG | 3,118 | 97.7% | 97.5% | 97.6% | 0.998 |
| Order Block | 434 | 66.8% | 66.4% | 66.6% | 0.685 |

FVG 的原始三根 K 線公式在這批測試上與規則標籤完全一致。模型有 71 筆誤報、78 筆漏報。Order Block 有 143 筆誤報、146 筆漏報。以上衡量模型與標籤的吻合程度。交易獲利與人工標註品質需要獨立驗證。這次交付為研究模型，交易系統維持原有規則設定。

RTX 5070 Ti 透過單 GPU 租約完成 18 輪 CUDA BF16 訓練，約 26 秒。PyTorch 保留記憶體峰值 150 MiB。已核對模型雜湊、逐筆分數與測試統計，並用 CPU 重新載入權重，從範例 CSV 辨識一筆同時成立的多方 FVG 與多方 Order Block。49 項規則與資料測試通過。

## 執行方式

在 `backend/` 使用現有 GPU 環境。資料、權重、逐筆分數和報告預設放在 `ml/experiments/pattern_detector/1.0.0/`。若要重現訓練，用 `--output` 指向新的目錄並在兩個步驟使用同一路徑。

```powershell
..\ml\.venv\Scripts\python.exe -m scripts.train_pattern_detector prepare --output ../ml/experiments/pattern_detector/replay
$env:OLLAMA_BASE_URL = 'http://127.0.0.1:11434'
$env:REDIS_URL = 'redis://127.0.0.1:6380/0'
.venv\Scripts\python.exe -m scripts.local_gpu train -- ..\ml\.venv\Scripts\python.exe -m scripts.train_pattern_detector train --output ../ml/experiments/pattern_detector/replay
..\ml\.venv\Scripts\python.exe -m scripts.train_pattern_detector predict --csv ../ml/experiments/pattern_detector/1.0.0/inference_example.csv
```

自備 CSV 使用 `open_time,open,high,low,close,volume`，開盤時間需包含時區，末 128 根需連續、為同一商品的 1H 已收盤 K 線。命令回傳最後一根收盤時間、四個分數及達門檻的型態。
