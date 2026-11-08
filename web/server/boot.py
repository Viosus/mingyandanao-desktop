"""网页版服务进程的进程级设置（2026-10-26 网页版第 0 期）。只在生产入口 `web/server/main.py` 调，测试不调。

一家厂一个进程（systemd 模板单元 `brain-web@<公司>`），所以「数据盘根」「本厂配置」按进程定是对的
（对外只有一个网址 `/brain/`，登录时按账号把会话交给那一家的进程，2026-11-08，`web/server/peers.py`）：
- 数据盘根 = 环境变量 `ERPF_WEB_DATA_ROOT`（`/opt/brain-web/data/<公司>`），像 conftest 那样换 `bll.config._data_root`
  ——`<data_root>/…` 全仓只认这一处（`bll/config.data_path`），换这一个就全换了；
- 关掉电脑版专有的后台活：去服务器取本厂资料 / 工厂能力（服务器上直接读私有配置）、新手引导自动标记、自动更新、
  ODA 下载、起 Edge 开 ERP、每日合同分析、后台合同草稿、使用画像。这几样各自的开关本来就是模块属性（测试与自检同样这么关）；
  要在网页版上开的，到做那一页的那一期再接（计划第七节）。
"""

from __future__ import annotations

import os
from pathlib import Path


def configure_process(data_root: str | os.PathLike | None = None) -> Path:
    root = Path(data_root or os.environ.get("ERPF_WEB_DATA_ROOT") or "")
    if not str(root) or str(root) == ".":
        raise RuntimeError("没有给数据盘根（环境变量 ERPF_WEB_DATA_ROOT）")

    import bll.config as cfg

    cfg._data_root = lambda: root   # noqa: SLF001 - 数据盘根只认这一处，同 conftest / 自检隔离的做法

    # 同机另几家：数据盘根旁边那几个目录里的 web/port.env（`/opt/brain-web/data/<公司>/web/port.env`）
    from web.server import peers

    peers.SCAN_ROOT = root.parent

    from bll import company, erp_web
    from bll.dwg import oda_install
    from bll.formats import contract_draft
    from bll.inbox import config as inbox_config
    from bll.knowledge import profile
    from bll.onboarding import seen
    from bll.rules import contract_learn
    from bll.update import client as update_client
    from bll.update import service as update_service

    company.FETCH_ENABLED = False
    inbox_config.PLANT_FETCH_ENABLED = False
    seen.AUTO = False
    update_service.AUTO = False
    update_client.block_network("网页版服务端不查电脑版的新版本。")
    oda_install.block_network("网页版服务端不去 ODA 官网。")
    erp_web.LAUNCH_ENABLED = False
    contract_draft.AUTO = False
    profile.AUTO = False
    contract_learn.AUTO = False
    return root
