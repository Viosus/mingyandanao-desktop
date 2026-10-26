"""明言大脑网页版（2026-10-26 起）。服务端在 `web/server/`，前端在 `web/client/`，部署在 `web/deploy/`。

计划与对齐账本见 `docs/claude/平台/29-网页版.md`。这个目录**不进电脑版安装包**：两份 spec 只收 `main.py` 的 import 闭包，
没有任何电脑版代码 import `web`（`tests/test_web_guards.py` 盯着）。
"""
