"""把 Markdown 切成可以引用的段落。

依標題切：同一節的內容放在一起，太長的再依段落切開，並讓相鄰的兩塊重疊一段，
避免一句話的前提剛好被切到另一塊。每一塊記得自己的標題路徑與在原文裡的行號。
"""

import re
from collections.abc import Iterator
from dataclasses import dataclass

TARGET_CHARS = 1_200
"""一塊大約多長。中文大致一個字一個 token，落在規格建議的 300–800 tokens 上下。"""
MAX_CHARS = 2_000
_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*$")
_FENCE = re.compile(r"^\s*(```|~~~)")


@dataclass(frozen=True, slots=True)
class Chunk:
    position: int
    heading: str
    """標題路徑，例如 `SMC 規則 > 流動性 > Sweep`。"""
    content: str
    line_start: int
    line_end: int


@dataclass(frozen=True, slots=True)
class _Block:
    text: str
    start: int
    end: int


def _sections(lines: list[str]) -> Iterator[tuple[str, list[tuple[int, str]]]]:
    path: list[tuple[int, str]] = []
    body: list[tuple[int, str]] = []
    is_code = False
    for number, line in enumerate(lines, start=1):
        if _FENCE.match(line):
            is_code = not is_code
        found = None if is_code else _HEADING.match(line)
        if found is None:
            body.append((number, line))
            continue
        yield " > ".join(title for _, title in path), body
        level = len(found.group(1))
        path = [*(item for item in path if item[0] < level), (level, found.group(2))]
        body = []
    yield " > ".join(title for _, title in path), body


def _blocks(body: list[tuple[int, str]]) -> Iterator[_Block]:
    """以空行分開的段落；單一段落超過上限時逐行切開（例如很長的表格）。"""
    current: list[tuple[int, str]] = []
    size = 0
    for number, line in [*body, (0, "")]:
        is_break = not line.strip()
        if current and (is_break or size + len(line) > MAX_CHARS):
            yield _Block("\n".join(text for _, text in current), current[0][0], current[-1][0])
            current, size = [], 0
        for offset in range(0, 0 if is_break else len(line), MAX_CHARS):
            piece = line[offset : offset + MAX_CHARS]
            if current and size + len(piece) > MAX_CHARS:
                yield _Block("\n".join(text for _, text in current), current[0][0], current[-1][0])
                current, size = [], 0
            current.append((number, piece))
            size += len(piece)


def _packed(blocks: list[_Block]) -> Iterator[list[_Block]]:
    group: list[_Block] = []
    size = 0
    for block in blocks:
        if group and size + len(block.text) > TARGET_CHARS:
            yield group
            last = group[-1]
            fits = len(last.text) + len(block.text) <= TARGET_CHARS
            group = [last] if fits and len(group) > 1 else []
            size = sum(len(item.text) for item in group)
        group.append(block)
        size += len(block.text)
    if group:
        yield group


def split_markdown(text: str) -> tuple[Chunk, ...]:
    chunks: list[Chunk] = []
    for heading, body in _sections(text.splitlines()):
        for group in _packed(list(_blocks(body))):
            chunks.append(
                Chunk(
                    position=len(chunks),
                    heading=heading,
                    content="\n\n".join(block.text for block in group),
                    line_start=group[0].start,
                    line_end=group[-1].end,
                )
            )
    return tuple(chunks)
