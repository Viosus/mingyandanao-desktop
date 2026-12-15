# -*- coding: utf-8 -*-
"""公司归属校验与账号配置的合并规则（2026-09-12「rds 和 oss 会随着公司变，但账号系统不会」）。

锁四件事：
- 令牌里的公司与本机配置对不上 → 未登录，并**说得出为什么**（Identity.why_not）；
- `server_id` 留空 = 不校验（老机器逐字不变）；
- `load_auth_config`：数据盘那份浅覆盖安装目录那份，但 `maintenance` / `credential_path`
  **只认安装目录**（服务器不该有替客户端换维护口令、或指挥它往任意路径写文件的权）；
- 报价页「导入成本模型价表」要 admin，单机模式仍放行。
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


def _future() -> str:
    return (datetime.now() + timedelta(days=7)).isoformat(timespec="seconds")


def _cred(tmp_path: Path, token: str) -> str:
    path = tmp_path / "credential.json"
    path.write_text(json.dumps({"token": token, "saved_at": datetime.now().isoformat(timespec="seconds")}),
                    encoding="utf-8")
    return str(path)


def _cfg(tmp_path: Path, token: str, **over) -> dict:
    cfg = {"enabled": True, "cloud_secret": _SECRET, "credential_path": _cred(tmp_path, token)}
    cfg.update(over)
    return cfg


# ================================================================ 公司校验

def test_a_token_from_another_company_is_not_logged_in(tmp_path):
    token = sign_gls1(_SECRET, "张三", "admin", "另一家", _future())
    who = service.current_identity(_cfg(tmp_path, token, server_id="jxqc"))
    assert not who.authenticated
    assert "另一家公司" in who.why_not or "不属于" in who.why_not
    assert not service.can_see_price(_cfg(tmp_path, token, server_id="jxqc"))


def test_the_matching_company_logs_in_and_carries_its_server_id(tmp_path):
    token = sign_gls1(_SECRET, "张三", "pro", "jxqc", _future())
    who = service.current_identity(_cfg(tmp_path, token, server_id="jxqc"))
    assert who.authenticated and who.via == "cloud"
    assert who.server_id == "jxqc" and who.why_not == ""


def test_an_empty_server_id_means_no_check(tmp_path):
    """留空 = 不校验：老机器（配置里没有这一项）行为逐字不变。"""
    token = sign_gls1(_SECRET, "张三", "pro", "随便哪家", _future())
    who = service.current_identity(_cfg(tmp_path, token, server_id=""))
    assert who.authenticated and who.server_id == "随便哪家"


def test_every_anonymous_identity_says_why(tmp_path):
    """「未登录」必须带原因——说不出为什么的未登录没法让人自己解决（铁律 6）。"""
    expired = sign_gls1(_SECRET, "张三", "pro", "jxqc",
                        (datetime.now() - timedelta(days=1)).isoformat(timespec="seconds"))
    assert service.current_identity(_cfg(tmp_path, expired)).why_not
    assert service.current_identity({"enabled": True, "cloud_secret": _SECRET,
                                     "credential_path": str(tmp_path / "没有.json")}).why_not


# ================================================================ 配置合并

def test_data_root_auth_yaml_overlays_but_cannot_touch_local_only_keys(tmp_path, monkeypatch):
    import bll.config as config

    installed = tmp_path / "installed"
    installed.mkdir()
    (installed / "auth.yaml").write_text(
        "enabled: false\ncloud_secret: old\nmaintenance:\n  passphrase_hash: LOCAL\n"
        "credential_path: C:/local/cred.json\n", encoding="utf-8")
    sent = tmp_path / "data" / "config"
    sent.mkdir(parents=True)
    (sent / "auth.yaml").write_text(
        "enabled: true\nserver_id: jxqc\ncloud_secret: new\n"
        "maintenance:\n  passphrase_hash: FROM_SERVER\ncredential_path: D:/evil.json\n",
        encoding="utf-8")
    monkeypatch.setattr(service, "_CONFIG_DIR", installed)
    monkeypatch.setattr(config, "user_config_dir", lambda: sent)

    merged = service.load_auth_config()
    assert merged["enabled"] is True and merged["server_id"] == "jxqc"
    assert merged["cloud_secret"] == "new"
    assert merged["maintenance"] == {"passphrase_hash": "LOCAL"}, "维护口令被下发覆盖了"
    assert merged["credential_path"] == "C:/local/cred.json", "凭证路径被下发改走了"


def _installed_and_sent(tmp_path, monkeypatch):
    import bll.config as config

    installed = tmp_path / "installed"
    installed.mkdir()
    (installed / "auth.yaml").write_text("enabled: false\ncloud_secret: TODO(plant)\n", encoding="utf-8")
    sent = tmp_path / "data" / "config"
    sent.mkdir(parents=True)
    monkeypatch.setattr(service, "_CONFIG_DIR", installed)
    monkeypatch.setattr(config, "user_config_dir", lambda: sent)
    return sent


def test_no_data_root_auth_yaml_means_never_provisioned_so_standalone_is_fine(tmp_path, monkeypatch):
    """从没下发过 = 正当单机，维持原状。"""
    _installed_and_sent(tmp_path, monkeypatch)
    conf = service.load_auth_config()
    assert conf.get("enabled") is False and service.BROKEN_KEY not in conf
    assert service.current_identity(conf).via == "standalone"


@every_row("bad", [
    b": : : not yaml",                                              # 缩进 / 语法敲坏
    b"",                                                            # 0 字节（磁盘截断、备份软件占用）
    "enabled: true\n# 中文注释\n".encode("gbk")[:-3] + b"\xff",     # 记事本 GBK 另存 + 截断
    b"- 1\n- 2\n",                                                  # 不是 dict
    b"cloud_secret: x\nserver_id: jxqc\n",                          # 是 dict 但没有 enabled 键
])
def test_a_broken_data_root_auth_yaml_never_falls_back_to_standalone_admin(tmp_path, monkeypatch, bad):
    """**下发过但读不出 = 判据坏了，按未登录处理，绝不退回单机 admin**（2026-09-13 erpf-49 审出，high）。

    原先读不出就静默退回安装目录那份模板（`enabled: false`）→ 单机模式 → 全员 admin：
    记事本按 GBK 另存一次、缩进敲错一格、0 字节，一台本该必须登录的现场机就静默变成全功能管理员，
    而 db.yaml / oss.yaml 仍指着这家公司的真库真桶。`auth_provision` 为了防服务器下发
    `enabled: false` 整份拒收，本机一份读坏的文件却走到逐字相同的终点。
    """
    sent = _installed_and_sent(tmp_path, monkeypatch)
    (sent / "auth.yaml").write_bytes(bad)
    conf = service.load_auth_config()
    assert conf.get("enabled") is True and conf.get(service.BROKEN_KEY)
    who = service.current_identity(conf)
    assert who.via != "standalone" and not who.authenticated
    assert "账号配置" in who.why_not and "未登录" in who.why_not        # 原因照说，不接下一步
    assert service.can_see_price(conf) is False and service.can("admin", conf) is False


def test_an_explicit_enabled_false_on_the_data_root_is_still_honoured(tmp_path, monkeypatch):
    """人手写一份 `enabled: false` 到数据盘是明确的选择，不算「坏了」。"""
    sent = _installed_and_sent(tmp_path, monkeypatch)
    (sent / "auth.yaml").write_text("enabled: false\n", encoding="utf-8")
    conf = service.load_auth_config()
    assert service.BROKEN_KEY not in conf and service.current_identity(conf).via == "standalone"


# ================================================================ 报价页的 admin 门

@pytest.fixture
def pricing_page():
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication

    _app = QApplication.instance() or QApplication([])
    from activity.pricing_activity import PricingActivity

    page = PricingActivity()       # 2026-12-04 价目表挪回报价页「价目表」那一段（导入成本模型价表在「加工费」页签）
    yield page
    page.deleteLater()
    _app.processEvents()


def test_cost_model_import_needs_admin_but_standalone_still_passes(pricing_page, monkeypatch):
    """看价（pro）与改价盘（admin）不是一回事；单机模式恒放行，老机器不变。"""
    from bll.auth.service import Identity

    calls: list[str] = []
    monkeypatch.setattr("bll.pricing.engine.seed_cost_model_book",
                        lambda conn: (calls.append("seeded"), (None, "导入了"))[1])

    monkeypatch.setattr(service, "current_identity",
                        lambda cfg=None: Identity("李四", "pro", "cloud", server_id="jxqc"))
    pricing_page._prices.fees._seed_cost_model()                # noqa: SLF001
    assert calls == [] and "维护价格" in pricing_page._hint.text()  # noqa: SLF001

    monkeypatch.setattr(service, "current_identity",
                        lambda cfg=None: Identity("本机", "admin", "standalone"))
    pricing_page._prices.fees._seed_cost_model()                # noqa: SLF001
    assert calls == ["seeded"]


# ================================================================ 侧栏头像块的身份

def test_sidebar_account_shows_standalone_and_explains_when_not_logged_in(monkeypatch):
    """身份原先在顶栏，2026-09-24 改版顶栏退休、搬进侧栏最底下的头像块（`ui/widgets/sidebar.py`）。

    口径随改版变了一处，是**有意的**：单机模式原先整块藏起来（老机器看不出变化），现在**也显示**
    「本机 · 单机模式」——得到侧栏底部永远有头像，藏起来会空一块（CLAUDE.md 2026-09-24 外壳那条第 5 点）。
    没变的是另一半：未登录要说出「看不到单价」，并且**说得出为什么**（why_not 进悬停说明）。
    """
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication

    _app = QApplication.instance() or QApplication([])
    from ui.widgets.sidebar import Sidebar

    bar = Sidebar()
    monkeypatch.setattr(service, "load_auth_config", lambda: {"enabled": False})
    bar.refresh_identity()
    assert not bar._account.isHidden(), "单机模式也要摆着头像块"                  # noqa: SLF001
    assert ps.account_text(bar) == "本机" and ps.account_detail(bar) == "单机模式"
    assert "全功能可用" in bar._account.toolTip()                               # noqa: SLF001

    monkeypatch.setattr(service, "load_auth_config", lambda: {"enabled": True})
    monkeypatch.setattr(service, "current_identity",
                        lambda cfg=None: service._anonymous("登录已过期"))       # noqa: SLF001
    bar.refresh_identity()
    assert ps.account_text(bar) == "未登录" and "单价" in ps.account_detail(bar)
    assert "登录已过期" in bar._account.toolTip()                               # noqa: SLF001
    bar.deleteLater()
    _app.processEvents()
