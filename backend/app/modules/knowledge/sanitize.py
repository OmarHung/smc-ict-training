"""清理要給 LLM 看的外部文字。

這是縱深防禦的其中一層，不是唯一一層：關鍵字比對擋不住所有的 prompt injection。真正的保證是
知識內容只會放在標明「不可信資料」的位置、LLM 拿不到有副作用的工具，而且它的決定只能否決交易。
"""

import re
import unicodedata
from dataclasses import dataclass

_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
_TAG = re.compile(r"</?[a-zA-Z][^>\n]{0,200}>")
_URL = re.compile(r"(?:https?|ftp|file|data|javascript):[^\s)>\]]+", re.IGNORECASE)
_KEPT_CONTROLS = frozenset("\n\t")
REMOVED = "[已移除的指令]"
_INSTRUCTIONS = re.compile(
    r"[^\n.。!！]*(?:"
    r"(?:ignore|disregard|forget|override)\s+(?:all\s+|any\s+|the\s+|your\s+)*"
    r"(?:previous|prior|above|system|earlier)\b"
    r"|you\s+are\s+now\b"
    r"|(?:reveal|print|show)\s+(?:the\s+|your\s+)*(?:system\s+prompt|api\s+key|credentials)"
    r"|(?:忽略|無視|忘記|覆寫)\s*(?:以上|先前|之前|前面|上述|所有|系統)[^\n。]{0,12}"
    r"(?:指令|規則|指示|提示|限制|設定)"
    r"|你現在是"
    r")[^\n.。!！]*[.。!！]?",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class Sanitized:
    text: str
    findings: tuple[str, ...]
    """動過哪些東西；有內容時，審核的人應該特別留意這份來源。"""


def _is_hidden(char: str) -> bool:
    """看不見的字元：控制字元、零寬字元、雙向文字控制（可以用來藏指令）。"""
    return unicodedata.category(char) in {"Cc", "Cf", "Co", "Cs"} and char not in _KEPT_CONTROLS


def sanitize(text: str) -> Sanitized:
    findings: list[str] = []
    normalized = unicodedata.normalize("NFC", text.replace("\r\n", "\n").replace("\r", "\n"))
    visible = "".join(char for char in normalized if not _is_hidden(char))
    if visible != normalized:
        findings.append("hidden_characters")
    steps = (
        ("html_comment", _COMMENT, ""),
        ("html_tag", _TAG, ""),
        ("url", _URL, "[連結]"),
        ("instruction", _INSTRUCTIONS, REMOVED),
    )
    cleaned = visible
    for name, pattern, replacement in steps:
        cleaned, count = pattern.subn(replacement, cleaned)
        if count:
            findings.append(name)
    return Sanitized(cleaned.strip(), tuple(findings))
