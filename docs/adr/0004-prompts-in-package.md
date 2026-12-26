# ADR-0004：prompt 放在 `backend/app/prompts`

狀態：採用（2026-12-26）

V2 規格建議放在 repository 根目錄。但後端映像的 build context 是 `backend/`，根目錄的檔案不在映像裡。
prompt 是程式的一部分（輸出格式、驗證與它互相依賴），所以跟程式放在一起、一起版本控制。

每一次審查都記錄 prompt 的 digest（system prompt + 輸出 schema）；內容有任何改變，舊的審查不能接著做。
