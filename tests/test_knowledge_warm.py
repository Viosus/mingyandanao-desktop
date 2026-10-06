# -*- coding: utf-8 -*-
"""启动 / 登录之后在后台刷一次规则与知识的本机快照（`bll/knowledge/startup.warm`）。

2026-10-05 旧规则迁移删掉之后（用户「旧规则迁移代码肯定是可以删了」，D14），`warm` 只剩刷快照这一件事；
设置页登录成功就在后台跑一次（`settings_activity._warm_after_login`，2026-10-04 审计 s4）照旧留着——
启动以后才登录的不用再重启一次，转格式与核对就带得上公司库里的规则与知识。

锁住的：
- `warm` 照刷快照、**不再碰数据盘上留着的旧转换规则**（不改名、不交提议、不记标记）；
- 设置页登录成功：后台跑一次、不在界面线程上；没登录成不跑。
（登录那一条原在 `tests/test_rules_migration.py`，随迁移那一份测试删掉时挪到这里。）
"""

from __future__ import annotations

import os
import threading

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

#: 一份改过的旧转换规则（老版本数据盘上的 `prompt_doc_format.md`）
_OLD = """# 单据格式细节

## common 每种单据都适用

一、需方和项目名称是两样东西，别混。

- `customer`（需方）= 下这一单的那家公司的全称，这一句是这台机器上改过的。

二、我们厂加的一条：日期照原件抄。
"""


def test_warm_refreshes_the_snapshot_and_leaves_old_rule_files_alone(monkeypatch) -> None:
    from bll.config import user_config_dir
    from bll.knowledge import sources, startup
    from bll.store import db

    cfg_dir = user_config_dir()
    cfg_dir.mkdir(parents=True, exist_ok=True)
    old = cfg_dir / "prompt_doc_format.md"
    old.write_text(_OLD, encoding="utf-8")
    calls: list = []
    monkeypatch.setattr(sources, "refresh_snapshot",
                        lambda conn, owner="": (calls.append(owner), (True, "已把 0 页写成本机快照。"))[1])

    startup.warm()

    assert calls == [""], "连上库就刷一次快照（没登录 = 公司共享那一份）"
    assert old.read_text(encoding="utf-8") == _OLD, "旧文件原样留着：迁移 2026-10-05 删了"
    assert not list(cfg_dir.glob("prompt_doc_format.md.*")), "不改名留底"
    assert not (cfg_dir / "rules_migrated.json").exists(), "不记「迁过」的标记"
    conn = db.connect()
    try:
        assert conn.execute("SELECT COUNT(*) FROM knowledge_pages").fetchone()[0] == 0, "不交提议"
    finally:
        conn.close()


def test_warm_never_raises_when_the_database_is_out_of_reach(monkeypatch, capsys) -> None:
    from bll.knowledge import startup
    from bll.store import db, dbapi

    def boom(*_a, **_k):
        raise dbapi.DbUnavailable("连不上公司数据库。")

    monkeypatch.setattr(db, "connect", boom)
    startup.warm()
    assert "快照这一次没刷" in capsys.readouterr().err


def test_logging_in_runs_the_warm_up_once_in_the_background(monkeypatch) -> None:
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    from activity.settings_activity import SettingsActivity
    from bll.auth import provision
    from bll.knowledge import startup

    calls: list = []
    monkeypatch.setattr(startup, "warm", lambda: calls.append(threading.current_thread().name))
    monkeypatch.setattr(provision, "login_and_provision", lambda u, p: (True, ["已登录"], "jxqc"))
    page = SettingsActivity()
    try:
        page._login_user.setText("czzhy")                    # noqa: SLF001
        page._login_pass.setText("pw")                       # noqa: SLF001
        page._do_login()                                     # noqa: SLF001
        page._warm_thread.join(10)                           # noqa: SLF001
        assert calls == ["knowledge-warm-after-login"], "登录成了：后台跑一次，不在界面线程上"
        monkeypatch.setattr(provision, "login_and_provision", lambda u, p: (False, ["账号或密码不对。"], ""))
        page._warm_thread = None                             # noqa: SLF001
        page._login_pass.setText("bad")                      # noqa: SLF001
        page._do_login()                                     # noqa: SLF001
        assert page._warm_thread is None and calls == ["knowledge-warm-after-login"], "没登录成不跑"   # noqa: SLF001
    finally:
        page.deleteLater()
