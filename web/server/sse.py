"""SSE（服务端推送）的文本格式（2026-10-26 网页版第 0 期）。

nginx 那边这几个路径要 `proxy_buffering off`（`web/deploy/nginx_brain_web.conf`），响应头另带 `X-Accel-Buffering: no`
（同销售端 `server/routers/chat.py` 的做法）。数据一律一行 JSON（`ensure_ascii=False`，中文原样）。
"""

from __future__ import annotations

import json

HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
MEDIA_TYPE = "text/event-stream"


def event(kind: str, data: dict, *, event_id: int | None = None) -> str:
    head = f"id: {event_id}\n" if event_id is not None else ""
    return f"{head}event: {kind}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def comment(text: str) -> str:
    """心跳：注释行，浏览器忽略，代理与连接不会因为太久没字节被掐掉。"""
    return f": {text}\n\n"
