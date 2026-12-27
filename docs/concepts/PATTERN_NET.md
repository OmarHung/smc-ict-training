# 用神經網路看 K 線（題目與及格標準）

> 狀態：題目、標準與程式完成，方法用假答案檢查過。**還沒有正式訓練，也沒有看過任何真正的結果。**
> 寫定日期 2026-12-27，版本 1.0.0。設定在 `backend/app/modules/pattern_net/spec.py`。

## 題目

> Displacement 成立的那一刻，只看之前的 K 線，能不能分出「這次比較會延續」和「這次比較不會」？

- **對象**：BTC、ETH 永續合約的 1H 與 4H Displacement（4,562 次、1,314 次）。4H 的 BOS 帶 Displacement 只有 274 次，不夠訓練，不做。
- **答案**：與 [`PATTERN_VALIDATION.md`](PATTERN_VALIDATION.md) 相同。收盤起算 48 根內，先往預測方向走 1 ATR 是命中，先往反方向是失敗。
- **模型看得到的**：型態那根（含）以前 128 根 K 線的漲跌、實體、上下影線、位置、成交量，以及 ATR 占價格的比例、時刻、是否週末。
  價格都換成 ATR 的倍數；看跌的型態上下翻轉後再輸入，模型只要學一個方向。
- **不做的事**：不改變規則、策略或模擬交易，也不讀封存資料。

## 怎麼訓練

1. **打底**：用全部的 K 線（1H 約 12 萬根、4H 約 3 萬根）學「之後先漲還是先跌 1 ATR」。型態只有幾千次，直接訓練太少。
2. **微調**：再只用型態成立的 K 線訓練。
3. 同一設定換 5 個亂數種子，取平均，不挑最好的。

網路是約三萬個參數的一維卷積網路。**設定固定，不搜尋超參數。**

依時間往前測試四次，每次重新訓練：

| 測試 | 訓練 | 驗證（決定何時停止、分數的門檻） |
|---|---|---|
| 2023 全年 | 2020-03～2022-06 | 2022-07～12 |
| 2024 全年 | 2020-03～2023-06 | 2023-07～12 |
| 2025 全年 | 2020-03～2024-06 | 2024-07～12 |
| 2026（到 12-25 附近） | 2020-03～2025-06 | 2025-07～12 |

前一段的答案一定在下一段開始前就已揭曉，否則那筆不用。總共 2 × 4 × 5 = 40 個模型。

**對照的簡單模型**：Research Lab 的 12 個特徵加上 Logistic Regression，切分相同，不需要 GPU。

## 及格標準

測試期的型態依分數分成高分與低分（門檻是驗證期分數的中位數）。比較的是「比隨機時刻多命中幾個百分點」，
而且只在同一年之內比：效果逐年變小，跨年比較會把年份誤認成模型的本事。

| # | 標準 |
|---|---|
| 1 | 高分減低分是正的，1H 與 4H 一起修正（Holm）後 p < 0.05 |
| 2 | 高分的比隨機時刻好，95% 區間下限大於 0 |
| 3 | 四個測試年裡至少三年的差是正的 |
| 4 | 高分減低分的幅度比簡單模型大，p < 0.05 |

| 結論 | 條件 | 接下來 |
|---|---|---|
| **候選** | 1～4 都符合 | 用新行情或封存資料再驗一次；開封要使用者同意 |
| **簡單模型就夠** | 1～3 符合、4 不符合 | 不採用神經網路；要不要研究簡單模型另外決定 |
| **沒有證據** | 1～3 有任何一項不符合 | 停止，不為了過關而調整設定重跑 |
| 樣本不足 | 測試期不到 200 次 | 不判斷 |

- 同一版只能正式跑一次：結果檔存在就拒絕再跑。改設定要換版本，並記錄成「又試了一次」。
- **就算是候選，也不代表能賺錢。** 這段行情已經看過很多次，而且這裡沒有計入交易成本。

## 看得出來的最小差距

以 200 組亂數答案量出的誤差推算（八成機會抓到）：**1H 大約 6 個百分點、4H 大約 11 個**。
比這更小的進步，這份資料看不出來；所以「沒有證據」不等於「證明沒有用」。

## 方法檢查（2026-12-27，全部使用假答案）

| 假答案 | 應該 | 1H | 4H |
|---|---|---|---|
| 丟硬幣 | 沒有證據 | −0.5（p = 0.82），沒有證據 | +0.4（p = 0.89），沒有證據 |
| 埋入規律（型態前第 3～6 根順向時命中 60%，否則 40%） | 分得出高低 | +17.9（+14.2～+21.6），比簡單模型多 14.4 | +12.6（+7.0～+18.5），沒有比簡單模型好 |

埋入的規律滿分是 20 個百分點：1H 幾乎學到全部，4H 因為樣本少只學到六成，也較難證明贏過簡單模型。
這些檢查每次只用一個種子，正式訓練用五個。

評分方法另外用簡單模型配 200 組丟硬幣的答案檢查：誤判率 1H 3.5%、4H 5.0%（設計值 5%），平均差是 0。

## 在 Windows PC 上執行

需要 NVIDIA 驅動程式、Python 3.12、Git。不需要 Docker、資料庫或任何金鑰。

```powershell
cd $HOME
git clone https://github.com/OmarHung/smc-ict-training.git    # 已經有的話：進目錄 git pull
cd smc-ict-training
mkdir data\raw\pattern_study -Force
```

從 Mac 的 `data/raw/pattern_study/` 複製 `BTC-USDT-SWAP.parquet`、`ETH-USDT-SWAP.parquet` 到剛建立的目錄。
**不要複製 `holdout` 目錄與 `.env`。** 程式會核對檔案內容，不同就不執行。

```powershell
py -3.12 -m venv ml\.venv
ml\.venv\Scripts\python.exe -m pip install torch --index-url https://download.pytorch.org/whl/cu132
ml\.venv\Scripts\python.exe -m pip install -r ml\requirements-gpu.txt

$env:PYTHONUTF8 = "1"
cd backend
..\ml\.venv\Scripts\python.exe -m pytest -q --noconftest tests\unit\test_pattern_net.py tests\unit\test_pattern_net_training.py
..\ml\.venv\Scripts\python.exe -m scripts.train_pattern_net check coin --timeframe 4H
..\ml\.venv\Scripts\python.exe -m scripts.train_pattern_net check planted --timeframe 4H
```

確認第一行是「裝置 cuda」、`coin` 是「沒有證據」、`planted` 分得出高低。`check` 只用假答案，可以重複跑。

正式訓練（**只跑一次**，標準確認之後才執行）：

```powershell
..\ml\.venv\Scripts\python.exe -m scripts.train_pattern_net run
```

結果存在 `ml\experiments\pattern_net\1.0.0.json`（不會提交到 git）。把檔案複製回 Mac 的同一個目錄，
或把畫面上的輸出貼回對話。不要因為結果不好而刪掉檔案重跑。

Mac 與 Linux 也能執行：環境建立方式相同，PyTorch 依官網安裝；程式依序選擇 CUDA、Apple GPU、CPU。
