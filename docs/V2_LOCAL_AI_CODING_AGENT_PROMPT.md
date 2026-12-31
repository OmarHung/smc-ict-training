# Coding Agent 增量升級 Prompt

你負責在現有 `smc-ict-training` 專案接入 RTX 5070 Ti 16GB 的本地推理與訓練路徑。主機已確認 RTX 5070 Ti 與 32 GiB RAM。64 GiB 仍是規劃。從當前分支繼續，先檢查 `git status`、工作區規則、各環境與目前完成的工作。稽核基準是 `691e35f`。專案規格、現況和驗收依下列文件執行。

- [原始 V2 規格](../SMC-ICT-Autonomous-Trading-AI-V2.md)
- [V2 遷移計畫](V2_MIGRATION_PLAN.md)
- [V2 實作狀態](IMPLEMENTATION_STATUS.md)
- [本地 AI 升級計畫與驗收矩陣](V2_LOCAL_AI_PLAN.md)
- [現有 LLM 評估與旁觀驗證](training/LLM_EVALUATION.md)

## 首批交付

依序實作遷移計畫的 **2a、2b、10a**。每項交付包含程式、測試、一次可重現的執行驗收、文件與可獨立回復的變更摘要。完成 mock 與 fixture 後，使用有權使用的本地模型做真實 smoke。若 runtime、權重、資料或 CUDA kernel 阻擋其中一項實測，驗證其餘項目並留下具體重現命令、可判讀的錯誤及未完成的 gate。依驗收結果決定後續工作。

### 2a 接入本地推理

1. 接在 `app/modules/llm/provider.py`、`types.py`、`adapters/llm/registry.py`。新增 opt-in Ollama adapter、對應設定、`.env.example` 和可選的 worker 配置。現有 backend 保持輕量，推理 runtime 在獨立程序。用受限的 Windows host 或隔離服務入口做實際連通測試。
2. 回傳既有 `LLMResponse`、`Usage`、`StopReason`／`LLMError`，保留多輪工具呼叫的 ID 與順序，將工具驗證交給既有 Gateway。覆蓋空回應、壞 JSON、拒答、輸出截斷、逾時、缺模型與 OOM。確認結構化回應與工具同輪的能力與退化路徑。使用可供稽核的錯誤碼，同時保護金鑰、私有推理與敏感 payload。
3. 檢查 `services/review_jobs.py` 的 provider identity、各工作建立與續跑邏輯，以及 review／evaluation／observation／reflection 的 schema。將本地模型 digest／量化／runtime／模板和執行 profile 釘在工作建立時，實際執行與恢復時核對。配置變更表現為新工作。保留舊工作可讀、可重播，歷史格式以測試固定。已核准的雲端比較使用獨立工作及明確成本、資料政策。

### 2b 限制單張 GPU 的資源

4. 以一張卡、一個 resident model、一個 active inference 為初始 profile。重用 Celery／Redis 工作入口，為審查、評估、反思、旁觀提供可取消、具 deadline 的有界佇列，將所有 GPU 入口接到同一資源管理機制。禁止憑 HTTP client timeout 假設 GPU 已釋放。實測第二請求排隊、同時進來的訓練請求、取消、OOM、runtime 重啟、租約程序中斷和重送 idempotency。
5. 用模型 tokenizer／模板做 prompt admission。計入所有工具和 schema、歷史回合、輸出與 reasoning 預留。從 4,096 context 和 1,024 生成上限測量，在保留 `as_of`、有效引用與風險輸入下裁減低優先內容。多角色沿用 `modules/agents/orchestrator.py` 的固定順序與 system prompts。CPU 任務及模擬交易工作維持原有執行條件。訓練先排空推理、卸載並驗證資源，再以獨立程序持有 GPU。
6. 利用 `/api/ps`、`keep_alive` 加 GPU 監測處理模型卸載及恢復。遵照升級計畫的同 profile 有限重試規則。先交付同模型跨角色共用，記錄 KV 狀態與必要的 cache 隔離。Model Router 的首版在建立工作時選固定 profile，CPU offload、大模型、KV 量化和其他 runtime 用對照實測逐項接入。

### 10a 實測並出具候選報告

7. 重用 `app/modules/llm_evaluation/` 與現有的評估服務。用版本固定的模型、量化和題庫，先試 Qwen3.5 4B、9B，之後再按本地計畫跑其餘候選。相同快照跑 single-agent，再做 multi-agent 對照。採集冷暖載入、queue、TTFT、tokens/s、p50/p95、全卡峰值 VRAM／RAM、OOM、工具成功與證據忠實度。報告逐 profile 填寫通過、失敗或未實測。品質門檻與交易效用指標分開。
8. 在 fixture 驗收穩定後，於隔離帳戶跑小範圍本地 shadow 驗收。核對逾期行為、審查時間與模擬帳戶前後帳本。模型通過行為題庫後，使用未來行情估計效用。比較依照原有統計門檻，樣本不足時記 `insufficient_data`。使用有效證據選擇工作 profile，保留 abstain、缺資料及注入確實送達的結果。

## 後續增量

- **7b、8–9** 用通過評估的本地 profile 驗證旁觀與反思，對相同案例做 RAG／Memory 消融。保留人工核准和結果成熟界線。
- **11–12** 先交資料匯出、授權、群組去重、時間切分及可復現 manifest。建立與 backend 和既有 Pattern Net 獨立的訓練環境，用小模型走完 NF4 adapter 訓練、存取及恢復，再評估 7–9B 和 12–14B。每次維持同設定 Base／SFT 對照。
- **15** 先交以 fixture 驗證的假設草案，再以 DSL、登記服務和共用額度接 development folds。由確定性執行器驗證研究。保留封存資料既有的人工一次送驗入口、過去已登記實驗、試驗上限及 2020–2026 型態實驗的停止條件。
- **13、14、16** DPO 與蒸餾按 SFT 的實測結果排程。RL 使用隔離的確定性環境。持續學習記錄 drift、challenger 報告與升級依據，保留人工核准、原子版本切換和回復。

## 相容性驗收

- V1 回測 fingerprint／checksum、既有 API schema 和資料遷移、已存審查的重播、paper 帳本、知識／記憶及 Pattern Net 4H forward 帳本均須可繼續使用。新增欄位採 additive，使用資料庫副本驗證舊版資料和遷移。現有 `LLM_PROVIDER=disabled`、`offline`、`anthropic` 仍為有效設定。
- 驗證方向錯誤、缺／過期證據、Critic 拒絕、風險限制、規則不符及 provider failure 都按既有語意處理。模型本身只能提出候選審查或研究草案。成交、部位、限額與風控由程式決定，保留 API／worker 的實盤停用防線。
- 先跑以下基準測試，再依實際改動補受影響的 integration、lint 與完整回歸。每個交付記錄 revision、設定、執行指令、結果、限制和回復方式。模型及評估輸出使用可重現的 manifest，權重、私有內容及大型資料留在現有 git 管理邊界。

```powershell
# 在 backend/ 執行
uv run pytest -q tests/unit/test_llm_provider.py tests/unit/test_agents.py tests/unit/test_llm_evaluation.py tests/unit/test_tool_gateway.py tests/unit/test_decision_modes.py tests/unit/test_risk_engine.py tests/unit/test_reflection_agent.py tests/unit/test_research.py tests/unit/test_training_algorithms.py
```
