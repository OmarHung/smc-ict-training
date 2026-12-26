"""檔案下載的回應。

檔案是先在記憶體裡整份產生好的。產生完之後它還要留在記憶體裡，直到客戶端讀完；
所以「同時有幾個下載」的名額要握到**送完**才歸還，不是產生完就歸還——否則客戶端只要
一直要檔案卻不讀，記憶體用量就沒有上限。

- 分塊送出：一次只把一小塊交給連線，客戶端讀得慢時不會在連線的緩衝區裡再多放一整份。
- 有時間上限：到了還沒送完就放棄（連線由伺服器關閉），名額與記憶體不會被不讀的客戶端佔住。
- 不管是送完、逾時、送不出去還是請求被取消，`on_finished` 都會被呼叫一次。
"""

import asyncio
import logging
from collections.abc import Callable

from fastapi import Response
from starlette.types import Receive, Scope, Send

logger = logging.getLogger(__name__)

SEND_TIMEOUT_SECONDS: float = 300
CHUNK_BYTES = 1024 * 1024


class DownloadResponse(Response):
    def __init__(
        self,
        content: bytes,
        *,
        media_type: str,
        filename: str,
        on_finished: Callable[[], None],
    ) -> None:
        super().__init__(
            content=content,
            media_type=media_type,
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )
        self._on_finished = on_finished

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            async with asyncio.timeout(SEND_TIMEOUT_SECONDS):
                await self._send_in_chunks(send)
        except TimeoutError:
            # 沒有送完就返回：伺服器會發現回應不完整而關閉連線，客戶端不會把它當成完整的檔案
            logger.warning("下載超過 %s 秒沒有送完，已中止", SEND_TIMEOUT_SECONDS)
        finally:
            self._on_finished()

    async def _send_in_chunks(self, send: Send) -> None:
        await send(
            {
                "type": "http.response.start",
                "status": self.status_code,
                "headers": self.raw_headers,
            }
        )
        content = memoryview(bytes(self.body))
        for offset in range(0, len(content), CHUNK_BYTES):
            chunk = bytes(content[offset : offset + CHUNK_BYTES])
            await send({"type": "http.response.body", "body": chunk, "more_body": True})
        await send({"type": "http.response.body", "body": b"", "more_body": False})
