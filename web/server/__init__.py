"""明言大脑网页版服务端（FastAPI）。

一家厂一个进程（`brain-web@<公司>`）：进程的数据盘根 = `/opt/brain-web/data/<公司>/`，它的 `config/` 里
`auth/db/oss/company/plant.yaml` 链到服务器上那家厂的私有配置，`llm.yaml` 链到共用那份——`bll.config` 一字不改就读到。
「这一次是谁」由 `web/server/deps.py` 按会话 cookie 绑进 `bll/context.py`，bll 里按人取值的那几处自然生效。

入口：生产 `web.server.main:app`（uvicorn）；测试 `web.server.testing.make_app`。
"""
