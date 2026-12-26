"""檔案下載的回應：分塊送出，送完（或送不出去）之後才通知呼叫端。"""

import asyncio
import logging
from typing import Any

import pytest

from app.api.v1 import downloads
from app.api.v1.downloads import DownloadResponse

pytestmark = pytest.mark.unit

SCOPE: dict[str, Any] = {"type": "http"}


async def receive() -> dict[str, Any]:
    return {"type": "http.request"}


class Recorder:
    """假的 ASGI send：記下收到的訊息，以及當時下載是不是已經被當成結束。"""

    def __init__(self) -> None:
        self.messages: list[dict[str, Any]] = []
        self.finished = 0
        self.finished_when_sent: list[int] = []

    def finish(self) -> None:
        self.finished += 1

    async def send(self, message: dict[str, Any]) -> None:
        self.messages.append(message)
        self.finished_when_sent.append(self.finished)

    @property
    def body(self) -> bytes:
        return b"".join(m["body"] for m in self.messages if m["type"] == "http.response.body")


def response_for(content: bytes, recorder: Recorder) -> DownloadResponse:
    return DownloadResponse(
        content, media_type="text/csv", filename="set-v1.csv", on_finished=recorder.finish
    )


async def test_file_is_sent_in_chunks_with_the_declared_length(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(downloads, "CHUNK_BYTES", 4)
    recorder = Recorder()

    await response_for(b"0123456789", recorder)(SCOPE, receive, recorder.send)

    start, *bodies = recorder.messages
    headers = {name.decode(): value.decode() for name, value in start["headers"]}
    assert (start["type"], start["status"]) == ("http.response.start", 200)
    assert headers["content-length"] == "10"
    assert headers["content-disposition"] == 'attachment; filename="set-v1.csv"'
    assert headers["content-type"].startswith("text/csv")
    assert [message["body"] for message in bodies] == [b"0123", b"4567", b"89", b""]
    assert [message["more_body"] for message in bodies] == [True, True, True, False]
    assert recorder.body == b"0123456789"


async def test_an_empty_file_is_a_complete_response() -> None:
    recorder = Recorder()

    await response_for(b"", recorder)(SCOPE, receive, recorder.send)

    start, last = recorder.messages
    assert dict(start["headers"])[b"content-length"] == b"0"
    assert (last["body"], last["more_body"]) == (b"", False)


async def test_caller_is_told_only_after_the_last_chunk_was_sent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(downloads, "CHUNK_BYTES", 4)
    recorder = Recorder()

    await response_for(b"0123456789", recorder)(SCOPE, receive, recorder.send)

    assert set(recorder.finished_when_sent) == {0}
    assert recorder.finished == 1


async def test_download_nobody_reads_is_given_up_after_the_time_limit(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(downloads, "SEND_TIMEOUT_SECONDS", 0.05)
    recorder = Recorder()

    async def never_drains(message: dict[str, Any]) -> None:
        await recorder.send(message)
        if message["type"] == "http.response.body":
            await asyncio.Event().wait()  # 客戶端不讀，送不出去

    with caplog.at_level(logging.WARNING, logger=downloads.__name__):
        await response_for(b"x" * 100, recorder)(SCOPE, receive, never_drains)

    assert recorder.finished == 1
    assert recorder.messages[-1]["more_body"] is True  # 沒有送完
    assert "沒有送完" in caplog.text


async def test_caller_is_told_when_sending_fails() -> None:
    recorder = Recorder()

    async def broken(message: dict[str, Any]) -> None:
        if message["type"] == "http.response.body":
            raise OSError("connection reset")

    with pytest.raises(OSError, match="connection reset"):
        await response_for(b"x" * 100, recorder)(SCOPE, receive, broken)

    assert recorder.finished == 1


async def test_caller_is_told_when_the_request_is_cancelled() -> None:
    recorder = Recorder()
    blocked = asyncio.Event()

    async def stuck(message: dict[str, Any]) -> None:
        if message["type"] == "http.response.body":
            blocked.set()
            await asyncio.Event().wait()

    task = asyncio.create_task(response_for(b"x" * 100, recorder)(SCOPE, receive, stuck))
    await blocked.wait()
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task
    assert recorder.finished == 1
