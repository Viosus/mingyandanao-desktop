# -*- coding: utf-8 -*-
"""账号系统在界面上真的接通了没有（2026-09-14 补的那批测试缺口）。

复核指出这几处「代码写了、没有任何用例走到」：顶栏的「已登录」那一支（2026-09-24 改版后是侧栏
头像块）、`MainWindow.refresh_identity` 的转发、设置页账号面板的内容、`db.connection_status` 里那句登录提示。
**「零调用 / 零用例」这件事在这个仓库咬过两次**（`blobs.upload_pending` 写好没人调；
`auth_provision.connect_account_service` 与 `status_text` 从落地到删除全程零调用），所以补上。

零联网、零真库：账号配置用 dict 注入，库用临时目录。
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.auth import service  # noqa: E402
from bll.auth.tokens import sign_gls1  # noqa: E402
from tests import probes_shell as ps  # noqa: E402
from tests.every_row import every_row

_SECRET = "s3cret-not-real"


def _cfg(tmp_path: Path, *, membership: str = "pro", sid: str = "jxqc",
         token_sid: str | None = None, **over) -> dict:
    token = sign_gls1(_SECRET, "张三", membership, token_sid if token_sid is not None else sid,
                      (datetime.now() + timedelta(days=7)).isoformat(timespec="seconds"))
    cred = tmp_path / "credential.json"
    cred.write_text(json.dumps({"token": token,
                                "saved_at": datetime.now().isoformat(timespec="seconds")}),
                    encoding="utf-8")
    cfg = {"enabled": True, "cloud_secret": _SECRET, "server_id": sid,
           "base_url": "http://106.15.230.133", "credential_path": str(cred)}
    cfg.update(over)
    return cfg


@pytest.fixture(scope="module")
def app():
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


# ================================================================ 侧栏头像块（原顶栏身份，2026-09-24 改版搬来）

def test_sidebar_account_shows_the_name_when_logged_in(app, tmp_path, monkeypatch):
    """「已登录」那一支此前没有任何用例——只测过「隐藏」和「未登录」两态。

    顶栏 2026-09-24 退休，身份搬进侧栏最底下的头像块；这条仍走**真签的令牌**一路过
    `current_identity`（不是手捏一个 Identity），锁的是「登录了，界面上真的看得到是谁、哪家公司」。
    """
    from ui.widgets.sidebar import Sidebar

    cfg = _cfg(tmp_path)
    monkeypatch.setattr(service, "load_auth_config", lambda: cfg)
    bar = Sidebar()
    bar.refresh_identity()
    assert not bar._account.isHidden()                         # noqa: SLF001
    assert ps.account_text(bar) == "张三"
    assert "专业" in ps.account_detail(bar) and "jxqc" in ps.account_detail(bar)
    assert "未登录" not in ps.account_text(bar) + ps.account_detail(bar)
    bar.deleteLater()
    app.processEvents()


def test_main_window_forwards_refresh_identity(app, monkeypatch):
    """设置页登录/登出后靠 MainWindow.refresh_identity 刷身份（改版后是侧栏头像块）；这条转发此前没测过。"""
    from activity.main_window import MainWindow

    win = MainWindow()
    calls: list[int] = []
    monkeypatch.setattr(win._sidebar, "refresh_identity",                # noqa: SLF001
                        lambda: calls.append(1))
    win.refresh_identity()
    assert calls == [1]

    # 头像块刷不出来不该拦住主流程（设置页登录/登出之后调它，异常吞掉）
    def boom():
        raise RuntimeError("头像块炸了")

    monkeypatch.setattr(win._sidebar, "refresh_identity", boom)          # noqa: SLF001
    win.refresh_identity()                                               # 不抛就算过
    win.close()
    win.deleteLater()
    app.processEvents()


# ================================================================ 设置页账号面板

def _rows(tmp_path, monkeypatch, cfg) -> dict[str, str]:
    from activity.settings_activity import SettingsActivity

    monkeypatch.setattr(service, "load_auth_config", lambda: cfg)
    return dict(SettingsActivity._account_rows())                        # noqa: SLF001


def test_the_account_panel_names_the_company(app, tmp_path, monkeypatch):
    """「这台机器配的是哪家公司」是这一轮的核心信息，界面上必须看得到。"""
    rows = _rows(tmp_path, monkeypatch, _cfg(tmp_path))
    assert rows["所属公司"] == "jxqc"
    assert rows["运行模式"].startswith("已登录")
    assert "张三" in rows["当前身份"]
    assert rows["单价与金额"] == "可查看"


def test_the_account_panel_says_which_company_when_they_do_not_match(app, tmp_path, monkeypatch):
    """配错公司时只说「你的账号不属于这家」不够——得说出「这家」是哪家，人才核对得了。"""
    cfg = _cfg(tmp_path, sid="jxqc", token_sid="另一家")
    rows = _rows(tmp_path, monkeypatch, cfg)
    assert "jxqc" in rows["所属公司"]
    assert rows["运行模式"].startswith("未登录")
    assert "不属于这家" in rows["当前身份"]
    assert rows["单价与金额"] == "不可查看（未登录）"


def test_the_account_panel_in_standalone_mode_says_full_access(app, monkeypatch):
    """单机模式如实标「全功能可用」，且不摆公司那一行（没有公司这回事）。"""
    monkeypatch.setattr(service, "load_auth_config", lambda: {"enabled": False})
    from activity.settings_activity import SettingsActivity

    rows = dict(SettingsActivity._account_rows())                        # noqa: SLF001
    assert "全功能可用" in rows["运行模式"] and "所属公司" not in rows


# ================================================================ 连库状态里的登录提示

@every_row("has_template", [True, False])
def test_connection_status_says_why_it_is_not_the_cloud_db_when_there_is_no_real_db_yaml(
        tmp_path, monkeypatch, has_template):
    """2026-09-12 起 db.yaml 随登录下发，连不上云库最常见的原因就是这台机器还没登录过。

    **两支都要说原因**：新机器实际命中的是「配置在、但主机口令还是 TODO 占位」那支
    （安装包总带着 `config/db.example.yaml`，「一个都没找到」几乎不发生）——
    2026-09-12 第一次加提示时只加在了走不到的那支上。2026-09-28 铁律 12：两支都只说
    「不是公司云数据库」+ 原因（占位 / 没找到），不再指去「账号与权限」面板。
    """
    from bll import config as cfg_mod
    from bll.store import db as db_mod

    root = tmp_path / "data"
    (root / "config").mkdir(parents=True)
    monkeypatch.setattr(cfg_mod, "_data_root", lambda: root)
    monkeypatch.setattr(db_mod, "load_db_config", lambda: {"engine": "sqlite"})
    monkeypatch.setattr(db_mod, "load_app_config", lambda: {})
    if not has_template:                       # 连模板都没有：走「一个都没找到」那支
        monkeypatch.setattr(cfg_mod, "config_search_paths",
                            lambda stem: [root / "config" / f"{stem}.yaml"])

    out = db_mod.connection_status()
    assert out["cloud"] is False
    assert "不是公司云数据库" in out["reason"] and "连接配置" in out["reason"], out["reason"]
    assert "账号与权限" not in out["reason"] and "设置页" not in out["reason"], out["reason"]
    assert ("占位" in out["reason"]) is has_template


# ================================================================ 只剩一个登录入口

def test_there_is_exactly_one_login_entry_point():
    """登录合一之后，界面里不许再有第二条「输账号密码取配置」的路。

    原先两处（「账号」面板的登录 + 模型面板的「登录并连接」）各做一半，做完任意一半都像做完了
    ——「登录了却连不上库」就是这么来的。这条护栏盯着别再长出第三个。
    """
    dead = ("connect_company_database", "connect_model_service",
            "connect_object_storage", "connect_account_service", "fetch_private_file")
    # 2026-10-04 这几条单份取配置的老路连定义都删了（它们不查 base_url 白名单、不做 _accept_auth
    # 与公司校验）。盯住别在 bll/auth 里再长回来——不只是界面别接它。
    import importlib

    for mod_name in ("provision", "auth_provision", "db_provision", "llm_provision",
                     "oss_provision"):
        mod = importlib.import_module(f"bll.auth.{mod_name}")
        for name in dead:
            assert not hasattr(mod, name), f"bll.auth.{mod_name} 又长回了单份取配置的老路：{name}"
    for folder in ("activity", "ui"):
        for path in (ROOT / folder).rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            for name in dead:
                assert name not in text, f"{path.name} 又接上了单份取配置的老路：{name}"
            # 密码输入框只该有一个（账号面板那个）。设置页「ERP 账号」那一格（2026-11-18，`_erp_pass`）是员工自己的
            # ERP 口令、只存本机给「录进 ERP」用，不取公司配置，不算第二条登录的路，点名放过
            boxes = [ln for ln in text.splitlines() if "EchoMode.Password" in ln and "_erp_pass" not in ln]
            assert len(boxes) <= 1, f"{path.name} 里有不止一个密码框"
