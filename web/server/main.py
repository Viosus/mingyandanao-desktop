"""网页版服务端的生产入口（2026-10-26 网页版第 0 期）：`uvicorn web.server.main:app --root-path /brain`。
（2026-11-08 起各家都挂在 `/brain` 下、只有一个网址，nginx 按 cookie `brain_company` 挑进程，`web/server/peers.py`。）

先 `boot.configure_process()`（数据盘根 = `ERPF_WEB_DATA_ROOT`、关掉电脑版专有的后台活），再建应用；
`ERPF_WEB_COMPANY` 给了就必须等于本厂 `auth.yaml` 的 `server_id`，对不上不启动（`app.check_startup`）。
不开多 worker：会话里的长任务、对话的挂起状态都在进程内存里（同销售端 `deploy/sales.service` 的理由）。
"""

from __future__ import annotations

import logging

from web.server.boot import configure_process

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
configure_process()

from web.server.app import create_app  # noqa: E402

app = create_app()
