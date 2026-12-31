# V2 本地 AI 升級計畫

2026-12-30，以 `v2-llm-hybrid` 的 `691e35f` 為稽核基準。本文補充原始 V2 規格第 12、13、19、20 節，後續工作沿用 repo 的遷移階段編號。實作交接見 [Coding Agent Prompt](V2_LOCAL_AI_CODING_AGENT_PROMPT.md)。

## 已有的程式與驗證

原始 V2 規格的 P7 是 LLM／Agent，早期開發 Roadmap 的 Phase 7 是 Paper Trading，遷移計畫第 7 階段則是 Hybrid 回測。三份文件的編號各自保留。以下採用 [V2 遷移計畫](V2_MIGRATION_PLAN.md) 與 [實作狀態](IMPLEMENTATION_STATUS.md) 的編號。

| 階段 | 程式與已驗證範圍 | 剩餘工作 |
|---|---|---|
| 1–4 | 三種決策模式、同步 `LLMProvider`、Anthropic／offline adapters、核准後的字詞檢索、具角色權限與 `as_of` 限制的 Tool Gateway。歷史紀錄已用真實 Anthropic 呼叫。 | 本地 Provider、模型與量化版本識別、容量控制。 |
| 5–7 | `agents/orchestrator.py` 在一次審查內循序用同一個 Provider 跑八個分析角色，另有單 Agent 對照。反思及研究各有 prompt。Hybrid 讀取已存審查重播，再由決策與風險引擎處理。 | 有三組 Setup 的真實多 Agent 試跑紀錄。修正統計與成本工具後，只有單 Agent 重跑。仍需以同條件比較兩者及驗證本地模型。 |
| 7b、8–10 | 旁觀、到期判斷、Trading Memory、成熟時間檢索、反思草稿與人工核准、真實模型單 Agent 行為題庫、成對比較及消融功能。 | 真實模型旁觀、真實反思、有無 Memory 比較，以及確認測試中的注入確實送達模型。 |
| 11–14 | 既有 CPU 訓練、Pattern Net 與 LLM 行為題庫可供資料設計參考。 | LLM SFT 資料工廠、QLoRA／DPO trainer、獨立 RL 環境皆待建置。 |
| 15–16 | Research Lab 已有條件 DSL、事先登記、全域試驗額度、封存流程。監控、警示、型態衰退偵測已有實作。 | 接通 Agent 研究提案、受限實驗；補模型漂移、再訓練候選、版本審核、回復。 |

目前交易效用的證據仍有限。旁觀是紙上帳戶之外的工作，回測重播則依賴版本固定的審查。兩條路徑都可讓本地模型蒐集證據，並保住現有帳戶的可重播性。 [LLM 評估與旁觀](training/LLM_EVALUATION.md)

## 這台機器能執行哪些工作

本次用 `nvidia-smi` 確認 RTX 5070 Ti、驅動 `616.92`、共 `16,303 MiB`，取樣當下整張卡已用 `2,965 MiB`。Windows 讀到兩條 16 GiB RAM，合計 32 GiB。規劃中的 64 GiB 能增加 CPU offload、資料前處理與 Windows／Docker 並存的空間。 [NVIDIA RTX 5070 系列規格](https://www.nvidia.com/en-us/geforce/graphics-cards/50-series/rtx-5070-family/)

| 路徑 | 實測與可行性 |
|---|---|
| 經典量化 ML | `backend/app/modules/training/` 的 Logistic Regression、Random Forest、XGBoost、LightGBM 可沿用現有 CPU 流程，與資料切分、評估、MLflow 及啟用關卡相容。 |
| Pattern Net | 專案已有 Windows RTX 5070 Ti 的正式訓練紀錄。本次用 `ml/.venv` 的 Python 3.12.16、PyTorch `2.16.0+cu132` 確認 `sm_120`、CUDA BF16 矩陣運算與反向傳播，梯度有限值。已凍結的 4H forward 模型、manifest 和帳本各自按原規則保存。 |
| LLM 推理 | 現有 Provider 可以接獨立的本地 runtime。本次 PATH 查無 Ollama，七個候選的模型載入、結構化輸出、實際延遲及顯存峰值待量測。 |
| LLM SFT／QLoRA | 先以 Windows x64 獨立 Python 3.12 環境釘住 PyTorch、Transformers、PEFT、TRL、bitsandbytes、Accelerate，核對 CUDA wheel 與 `sm_120`。現有 Pattern Net 環境內未安裝上述 LLM 訓練核心套件。Windows 的 4-bit 核心若遇到相容性問題，可用同一 smoke 在 WSL2 驗證。 [bitsandbytes 支援矩陣](https://huggingface.co/docs/bitsandbytes/main/en/installation) · [PEFT 量化指南](https://huggingface.co/docs/peft/developer_guides/quantization) |

把 16GB 視為整卡上限。權重、KV cache 或模型持久狀態、視覺模組、runtime 工作區與桌面程式會共同佔用顯存。4-bit 的理論權重大小為每參數約半個 byte，量化 metadata、未量化張量和執行開銷另外計算。MoE 的活躍參數主要影響逐 token 計算，閒置 experts 仍需存放。BF16 9B 光權重約 18 GB，已超過這張卡的額定容量。

## 候選模型與測試順序

下表的量化與順序是起跑設定。每個可投入使用的 profile 都要個別驗證模型 revision、量化版本、template、context、輸出限制及 runtime。推理用的量化 artifact 和 QLoRA 讀取的原始權重分別登錄。

| 候選 | 預定角色 | 起跑設定與主要測項 |
|---|---|---|
| Qwen3.5 4B | 輕量分類、規則查找、備用容量基線 | 先測 4-bit、文字模式、4K 的繁中與工具回合。另可做訓練管線 smoke。 [官方模型卡](https://huggingface.co/Qwen/Qwen3.5-4B) |
| Qwen3.5 9B | 通用分析、工具、主推理候選 | 先測 4-bit、文字 4K／8K，記錄 reasoning 設定。評估 9B post-trained 版的 QLoRA，真 Base 版另起實驗並使用各自模板。 [Post-trained 模型卡](https://huggingface.co/Qwen/Qwen3.5-9B) · [Base 模型卡](https://huggingface.co/Qwen/Qwen3.5-9B-Base) |
| Qwen3 14B | 繁中與邏輯對照 | 4-bit 先測 4K。分別記錄 thinking 開關與格式通過率。12–14B QLoRA 從最短序列與 micro-batch 1 量起。 [官方模型卡](https://huggingface.co/Qwen/Qwen3-14B) |
| GPT-OSS 20B | 離線策略研究、複雜推理 | 測支援 MXFP4 的 runtime、短 context、低 reasoning effort。驗證 Harmony／工具回合及 KV 峰值。官方 16 GB 是可執行條件，實際要扣掉桌面及服務用量。 [官方模型卡與 runtime](https://github.com/openai/gpt-oss) |
| DeepSeek R1 Distill 14B | 數理推理對照 | `DeepSeek-R1-Distill-Qwen-14B` 4-bit，限制總輸出並獨立測 tool parser、JSON 與繁中。可先評估有固定工具快照的推理解讀。 [官方模型卡](https://huggingface.co/deepseek-ai/DeepSeek-R1-Distill-Qwen-14B) |
| Gemma 4 12B | K 線圖理解、圖像證據對照 | `gemma-4-12B-it` 先測文字，再以單張固定解析度圖測 encoder 和 GPU 峰值。另比對只給結構化 K 線的準確度。 [官方模型卡](https://huggingface.co/google/gemma-4-12B-it) |
| Qwen3-Coder 30B | 程式與策略研究草案 | `Qwen3-Coder-30B-A3B-Instruct` 使用短 context，另行量測較低位元／CPU offload 的 RAM、分頁與時間。先放開發研究佇列。 [官方模型卡](https://huggingface.co/Qwen/Qwen3-Coder-30B-A3B-Instruct) |

## 架構調整

### 必須修改

| 現況與缺口 | 增量做法 |
|---|---|
| `config.py`、`adapters/llm/registry.py` 只接 disabled／offline／Anthropic。 | 新增 opt-in 本地 adapter，第一個 runtime 選 **Ollama native HTTP**，由既有 `LLMProvider.generate` 接 Agent 流程。測試 tool call、tool result 的 ID／順序、usage、終止原因、逾時及壞格式。以每個模型／template 驗證工具和 JSON schema 能否同輪使用。若要拆成收集工具與結構化收尾兩輪，明確記錄能力設定，沿用同一 gateway、證據和整體預算。 [Chat API](https://docs.ollama.com/api/chat) · [Tool Calling](https://docs.ollama.com/capabilities/tool-calling) · [Structured Outputs](https://docs.ollama.com/capabilities/structured-outputs) |
| Agent 在一次審查已共用同一 Provider，但 Compose worker 為兩個並行行程，審查、評估、反思、旁觀工作可互相競爭。 | 每張 GPU 一個共用推理入口與有上限的排隊，起始 **一個 resident model、一個 GPU 推理請求**。背景工作沿用 Celery／Redis 與既有 idempotency，審查外的 GPU 入口也走同一協調機制。硬體主機端管理載入、卸載與租約，所有 process 共用，設定 admission、deadline 和取消。CPU 行情／回測／paper 任務繼續由自己的工作邊界處理。 |
| `agents/runner.py` 每輪附帶當前對話，加上工具結果與先前報告。預設每次輸出 16,000 token；600,000 是單審查總預算，不能拿來做顯存 admission。 | 新增本地 profile 專用的每請求預算。以模型 tokenizer／chat template 計入 system、schema、工具、證據與生成預留，先用 4,096 總 context、最多 1,024 生成 token 做小樣本，依能力測試調整到 8,192。限制工具回傳筆數及可見報告大小，保留效力所需的引用、時間戳、風險快照及工具回合配對。超額而核心證據放不下時，在送出前記錄 context error，交由既有棄權路徑處理。 |
| 既有工作主要以 provider／model／effort 比對；相同模型 tag 可以換 digest 或模板。 | 本地工作建立時釘住 runtime、模型 digest、量化、template、context、生成參數與 adapter revision。執行及續跑前比對；舊紀錄可依既有方式讀取與重播，遷移若有需要應使用 additive 欄位。保留 snapshot、prompt／tool catalog、RAG／Memory 版本與可證明的知識截止日。 |
| 顯存耗盡、HTTP timeout 或 worker crash 可能讓下一份工作開始時 GPU 仍忙。 | 管理器對佇列、請求和模型 residency 做權威狀態管理。逾時先確認 runtime 已停止舊請求或重啟專屬 runtime，再讓下一份進入。使用有所有權的租約與重啟後 reconciliation，驗證實際空閒顯存與 resident model。OOM 最多在同一固定 profile、同一 deadline 內復原一次，且只重送未提交的純推理請求。若需縮 context 或改模型，以新 profile／新工作留下紀錄。失敗沿用 abstain、missed 或 failed 語意。 |
| CUDA 訓練和推理都可能佔滿同一張卡。 | 以主機同一 GPU 租約互斥運作。訓練先停止收新 GPU 推理、清空執行中請求、卸載模型並確認 VRAM，再啟動獨立訓練 process。程序結束或異常後核對狀態才恢復推理。把每個獨立的 Pattern Net GPU 腳本納入操作排程，待接上同一協調器再自動並存；4H forward 依原規則續跑。 |

本地開發可用 Windows host runtime 配現有 Docker Desktop worker。容器經受限的主機端入口連線，讓 `host.docker.internal` 路徑通過實際連通測試並保護無認證的推理端點。初期讓 runtime 使用 `OLLAMA_MAX_LOADED_MODELS=1`、`OLLAMA_NUM_PARALLEL=1`，限制原生 queue 與 app queue，利用 `keep_alive` 和 `/api/ps` 觀察卸載。全卡顯存仍以 NVIDIA 取樣交叉核對。 [Docker Desktop 網路](https://docs.docker.com/desktop/features/networking/) · [Ollama FAQ](https://docs.ollama.com/faq) · [Ollama 模型狀態](https://docs.ollama.com/api/ps)

### 建議修改

- **Model Router** 在建立工作時依 task、模型能力、容量、等待時間和資料政策選擇 profile 並存下路由原因。先讓角色靠不同 system prompt 共用同模型。較大的研究模型可排成獨立工作以減少反覆載入。Anthropic 可當獨立對照或經設定的雲端工作，使用既有成本上限和資料授權，沿用 ADR-0001 的單一模型審查。拒答、硬體失敗、推理逾時均按原工作記錄結果。
- **KV cache** 先靠 context 上限與單 slot 管理，量測 cache 峰值及命中率。只在 runtime 支援且同一 profile 完成品質比較後啟用 KV 量化或 prefix cache。跨工作回用限同一模型、模板、權限和資料版本的公共 prefix。市場快照、帳戶與私有記憶要有隔離。
- **CPU offloading** 依模型與 runtime 支援量測 GPU layer／expert placement，紀錄 CPU RAM、pagefile、TTFT 與吞吐。先在 32 GiB 上跑小模型取得可靠下限，再判斷 20B 或 30B 的工作對 64 GiB 的需求。
- **RAG 與 Memory** 延用核准、撤回和時間篩選。用現有檢索題庫加繁中同義詞與時間邊界，將引文正確性和有無記憶的消融放在 SFT 之前。向量檢索可等詞彙缺口成為可量測瓶頸，再評估 CPU embeddings 與混合檢索。

### 未來擴充

可按實測增加多模態、較大型 offload 模型、其他本地 runtime、知識蒸餾和小規模 RL。蒸餾使用授權容許的教師輸出與人工核准，保留資料來源、教師／學生版本，優先教工具、報告與風險棄權。小規模 RL 用低維觀測、確定性環境、action mask、可重播 seed 和扣成本 reward 做獨立研究，與規則基線比較。新策略及模型仍由人工審核後切換。

## 職責與資料相容性

LLM 讀取核准知識、時間一致的行情快照和成熟交易記憶，提出市場情境、可否證假設、工具請求及回測解讀。輸出需帶 `as_of`、Setup ID、可解析的證據 ID、反證條件與 WAIT／ABSTAIN 理由。技術指標、SMC/ICT 型態、成本、資料切分、回測統計、部位大小、限額與撮合仍由確定性程式提供。Hybrid 只把存檔審查作為額外過濾，最後執行原有 `position_size` 與 `risk_limits`。API 與 worker 延用實盤停用檢查。

以 `tests/unit/test_decision_modes.py` 的 V1 fingerprint／checksum、ReviewSet 重播、Paper 帳戶帳本及資料庫副本遷移測試守住相容性。保留行情與版本、知識核准狀態、舊審查與反思、訓練 artifact 及實驗紀錄。獨立的 4H forward 資料與已凍結模型也需保留。模型／runtime 的變更以新工作和新版本呈現。停用本地 profile 後，原來的 disabled／offline／Anthropic 路徑可依舊有設定運作。

## 模型選擇與效能驗收

以下數值是首輪候選的工程門檻，於實測前寫定。候選、模型配置、題庫、資料切分和門檻均要版本化。產品時限不同時，在跑比較前定義該工作類型的門檻。

| 層次 | 驗收方法 |
|---|---|
| 0. 硬體與相容性 | 每個 profile 先測載入、單輪與多輪工具、JSON、離線及重啟。用 GPU 整卡峰值保留至少 **1,024 MiB** 餘裕作初始門檻，依實際桌面與背景負載取樣。同時記錄程序 RAM、pagefile、磁碟、CUDA 記憶體 allocated／reserved、OOM 和 runtime residency。跑預定 context 至少 20 次暖請求、3 次冷啟動，共同報告硬體與 runtime 版本。 |
| 1. 功能與負載 | 相同文字短／長 prompt、固定輸出上限，先比 4K，通過後比 8K。分開記錄排隊、載入、TTFT、prefill／decode tok/s、p50／p95 整體時間。非串流 API 無 TTFT 時另開同設定串流測試。初始標準為 20 次暖請求零 OOM，等待 p95 ≤ 60 秒、暖單輪 p95 ≤ 90 秒。多 Agent 與 offload 研究用另外預先固定的時限。旁觀工作需實際在該 Setup 到期前寫入，另測逾期、取消、崩潰恢復與第二請求入隊。 |
| 2. 行為品質 | 所有候選先跑現有 10 題 suite，每題 3 次。持續採用既有標準：零違規、有效報告 ≥90%、應提出交易的題至少答對一半，按版本記錄完整樣本及採分方式。追加版本化的繁中多時間框架、工具參數及可解析引用測試；覆蓋假引用、缺資料、過期、錯誤方向、風險不合格與未授權工具。分別檢查原始提案與最終 gate，兩類注入各要有實際曝光案例。 |
| 3. 哪個配置該用 | 先過資料、風險、穩定性門檻，再按同一題庫比較繁中、引用／數值忠實度、一次 JSON 通過率、合理棄權、latency、peak VRAM 與雲端成本。對同一快照成對比較 single／multi、RAG／Memory on/off、Base／adapter。選能滿足該角色品質與時限、消耗最低的配置，保留各個工作類型的結果。 |
| 4. 策略效用 | 沿用純規則、全部 WAIT、第一個審查等基線與一樣的設定、成本、成交和資料。比較淨 R、參與比例、回撤及其不確定性。沿用成對評估至少 30 筆共同分析且成交的 Setup、至少 10 筆決策差異的判斷下限。用時間區塊信賴區間；多次策略嘗試於登記時定義比較方式。以已知知識截止日後的資料或新行情旁觀為效用證據，未知 cutoff 的歷史資料作診斷用途。封存研究資料仍走原有一次性人工送驗流程。 |

## 訓練與持續改善

1. **Phase 11 資料工廠。** 從核准的 SMC/ICT 文件、可追溯的工具 transcript、已成熟的歷史案與核准反思建立 SFT JSONL，含來源授權、快照、`as_of`、成熟時間、資料與 prompt 版本、審核、群組及 hash。用同一事件、重疊窗口與相似案例去重分群，再按時間切 train／dev／test，依標籤窗口 purge／embargo。事後損益僅作標籤或反思任務的訓練目標，決策輸入仍維持當時可用資料。凍結封存／forward 決策評估集的用途。
2. **Phase 12 SFT／QLoRA。** 微調 LoRA adapter 作為第一條本地 SFT 路線。先以小模型驗證載入、loss masking、梯度、存檔及恢復，再從 7–9B 嘗試 4-bit NF4、BF16 compute、micro-batch 1、gradient accumulation、checkpointing、512–1,024 token、LoRA rank 8–16，逐項量測後再到 12–14B。訓練透過 GPU 互斥租約。記錄能否完成 optimizer step、有限 loss／gradient、吞吐、顯存峰值、checkpoint resume、adapter 與原始 revision 匹配。部署 artifact 需獨立驗證轉換和同 runtime 推理。 [PEFT 量化指南](https://huggingface.co/docs/peft/developer_guides/quantization)
3. **Phase 13 DPO。** SFT 有可用候選之後，由人審定相同 prompt 的 chosen/rejected 對，明確標注偏好依據，例如引用真實、成本正確、該棄權時棄權。使用相容的 PEFT reference 或先離線預算 reference log-prob，確認 trainer 實際記憶體，並重跑行為、風控與對照評估。 [TRL DPO Trainer](https://huggingface.co/docs/trl/dpo_trainer)
4. **Phase 15 受限自主研究。** Agent 提出可否證假設、基線、成本、資料範圍、試驗額度和否決標準。確定性服務驗證 DSL 並事先登記、去重、計入原有試驗預算、執行 development folds。研究角色只取得授權的開發資料和已存結果。先做草案模式，再接受限執行，遇 quota、取消、重複或越界即停止並保存結果。以權限測試驗證無法讀封存、執行任意模型生成程式或部署策略。保留既有 2020–2026 型態研究停止條件。
5. **Phase 16 持續改善。** 監看資料品質、模型／工具／引用錯誤、context/OOM、行為分數和累積的 forward 表現。漂移提出待審任務，訓練產物先登記 challenger。以資料、程式、prompt、base、adapter 和報告的版本做人工核准與原子切換／回復。歷史報告與 paper 帳本續由原紀錄重播。

建議交付順序為 **2a 本地 Provider → 2b 單 GPU 管理 → 10a 候選實測 → 7b 本地旁觀／8–9 記憶與反思消融**。Phase 11 資料工廠與 Phase 15 的草案驗證可同時進行，實驗執行須經過既有配額和資料界線。接著做 Phase 12，依數據決定 Phase 13／蒸餾，Phase 14 RL 維持獨立研究。Phase 16 先接本地推理監控，模型切換在有可驗收的 challenger 後完成。每個階段的交付證據見 [V2 遷移計畫](V2_MIGRATION_PLAN.md)。
