# ADR-0001：LLM Provider 介面與 Anthropic adapter

狀態：採用（2026-12-26）

## 決定

- 領域程式只依賴 `app/modules/llm/provider.py` 的 `LLMProvider`；SDK 只出現在 `app/adapters/llm/`。
- 第一個 adapter 使用 Anthropic 官方 SDK，模型預設 `claude-opus-5-6`，可用 `LLM_MODEL` 更換。
- 預設 `LLM_PROVIDER=disabled`：沒有設定就不會有任何對外呼叫，也不會產生費用。
- `offline` provider 是寫死的規則，只供測試與展示；使用它的審查一律標示 `is_simulated`，不得當成 LLM 的成績。
- **不啟用** server-side `fallbacks`。拒答（`refusal`）時記成 ABSTAIN，不換另一個模型回答：
  一份審查裡混用兩個模型，就無法說「這是哪個模型的表現」，知識截止日也可能不同。

## 後果

- Opus 5.6 要求組織允許 30 天資料保留；採用 zero data retention 的組織必須換模型。
- 要加入其他供應商時，新增一個 adapter 並在 `registry.py` 登記即可。
