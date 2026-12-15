# -*- coding: utf-8 -*-
"""对抗式复核（2026-09-13，六路审读账号系统客户端侧 0824d22..308b617）核实成立的那批修复，逐条锁定。

驳斥那一步 72 个 agent 撞上会话额度没跑成，所以这些发现是人工逐条核过才修的；
每条用例的 docstring 写明它防的是什么，免得以后被当成「太严了」放宽。零联网。
"""

from __future__ import annotations

import json
import math
import sys
from datetime import datetime, timedelta
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.auth import service  # noqa: E402
from bll.auth.auth_provision import base_url_allowed, validate_auth_yaml  # noqa: E402
from bll.auth.provision import login_and_provision, refresh_provision  # noqa: E402
from bll.auth.tokens import sign_gls1  # noqa: E402
from tests.every_row import every_row

_SECRET = "company-secret-not-real"
_BASE = "http://106.15.230.133"


def _future() -> str:
    return (datetime.now() + timedelta(days=30)).isoformat(timespec="seconds")


def _auth_yaml(**over) -> str:
    cfg = {"enabled": True, "server_id": "jxqc", "cloud_secret": _SECRET, "base_url": _BASE}
    cfg.update(over)
    return "".join(f"{k}: {'true' if v is True else 'false' if v is False else v}\n"
                   for k, v in cfg.items() if v is not None)


@pytest.fixture
def home(tmp_path, monkeypatch):
    """可写配置目录、凭证路径都指到 tmp_path；账号配置是「已下发过」的样子。"""
    import bll.config as config

    monkeypatch.setattr(config, "user_config_dir", lambda: tmp_path / "config")
    conf = {"base_url": _BASE, "timeout_s": 5, "cloud_secret": _SECRET, "server_id": "jxqc",
            "credential_path": str(tmp_path / "credential.json")}
    monkeypatch.setattr(service, "load_auth_config", lambda: dict(conf))
    return tmp_path


def _write_cred(tmp_path: Path, *, token: str, session: str = "s" * 40,
                saved_at: str | None = None) -> Path:
    p = tmp_path / "credential.json"
    p.write_text(json.dumps({"token": token, "session_token": session, "username": "张三",
                             "saved_at": saved_at or "2020-01-01T00:00:00"}), encoding="utf-8")
    return p


def _server(*, auth_text=None, missing=(), expired=False):
    seen: list[str] = []
    bodies = {"/erpf-private/auth.yaml": auth_text if auth_text is not None else _auth_yaml(),
              "/erpf-private/db.yaml": "engine: mysql\n",
              "/erpf-private/oss.yaml": "enabled: true\n",
              "/erpf-private/llm.yaml": "text: {}\n"}

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        seen.append(path)
        if expired:
            return httpx.Response(401, json={"detail": "登录已过期"})
        if path in bodies:
            return httpx.Response(404) if path in missing else httpx.Response(200, text=bodies[path])
        return httpx.Response(404)

    return httpx.MockTransport(handler), seen


def _stub_other_validators(monkeypatch):
    monkeypatch.setattr("bll.auth.db_provision.validate_db_yaml", lambda t: ({"engine": "mysql"}, ""))
    monkeypatch.setattr("bll.auth.oss_provision.validate_oss_yaml", lambda t: ({"enabled": True}, ""))
    monkeypatch.setattr("bll.auth.llm_provision.validate_llm_yaml", lambda t: ({"text": {}}, ""))


# ================================================================ 「刷新配置」

def test_refresh_installs_everything_and_touches_saved_at(home, monkeypatch):
    """刷新 = 一次回连账号服务：四份都换新，且凭证的 saved_at 更新（cache_ttl_s 那道闸门要记的时刻）。"""
    _stub_other_validators(monkeypatch)
    _write_cred(home, token=sign_gls1(_SECRET, "张三", "admin", "jxqc", _future()))
    transport, seen = _server()
    ok, lines = refresh_provision(transport=transport)
    assert ok and len([ln for ln in lines if "已取回" in ln]) == 4
    for name in ("auth.yaml", "db.yaml", "oss.yaml", "llm.yaml"):
        assert (home / "config" / name).is_file()
    saved = json.loads((home / "credential.json").read_text(encoding="utf-8"))["saved_at"]
    assert saved.startswith(str(datetime.now().year))


def test_refresh_stops_when_auth_yaml_is_rejected(home, monkeypatch):
    """**auth.yaml 验不过就停**，db/oss/llm 一份都不换——否则正是「人属 A 公司、库和桶属 B 公司」。"""
    _stub_other_validators(monkeypatch)
    _write_cred(home, token=sign_gls1(_SECRET, "张三", "admin", "jxqc", _future()))
    transport, seen = _server(auth_text=_auth_yaml(cloud_secret="另一家的密钥"))
    ok, lines = refresh_provision(transport=transport)
    assert not ok and any("对不上" in ln for ln in lines)
    assert "/erpf-private/db.yaml" not in seen
    assert not (home / "config" / "db.yaml").exists()


def test_refresh_stops_when_auth_yaml_is_missing(home, monkeypatch):
    _stub_other_validators(monkeypatch)
    _write_cred(home, token=sign_gls1(_SECRET, "张三", "admin", "jxqc", _future()))
    transport, seen = _server(missing=("/erpf-private/auth.yaml",))
    ok, lines = refresh_provision(transport=transport)
    assert not ok and any("绑定公司" in ln for ln in lines)
    assert not (home / "config" / "oss.yaml").exists()


def test_refresh_says_the_session_expired(home):
    """会话过期要说成「登录过期」，别说成连不上；2026-09-28 铁律 12 起不再接「到设置页…重新登录」。"""
    _write_cred(home, token=sign_gls1(_SECRET, "张三", "admin", "jxqc", _future()))
    transport, _seen = _server(expired=True)
    ok, lines = refresh_provision(transport=transport)
    assert not ok and "过期" in lines[0] and "账号" in lines[0]
    assert "上面" not in lines[0] and "设置页" not in lines[0]


def test_a_missing_piece_says_the_old_one_is_still_in_use(home, monkeypatch):
    """服务器上没有 db.yaml、而本机还留着上一家的：必须说「本机仍在用之前取回的那一份」。"""
    _stub_other_validators(monkeypatch)
    (home / "config").mkdir()
    (home / "config" / "db.yaml").write_text("engine: mysql\nhost: 上一家\n", encoding="utf-8")
    _write_cred(home, token=sign_gls1(_SECRET, "张三", "admin", "jxqc", _future()))
    transport, _seen = _server(missing=("/erpf-private/db.yaml",))
    ok, lines = refresh_provision(transport=transport)
    assert ok
    assert any("公司数据库" in ln and "之前取回" in ln for ln in lines)

    # 登录那条路同样要说
    transport2, _ = _server(missing=("/erpf-private/db.yaml",))

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/auth/login":
            return httpx.Response(200, json={"token": "s" * 40, "profile": {
                "server_token": sign_gls1(_SECRET, "张三", "admin", "jxqc", _future())}})
        return transport2.handler(request)

    ok2, lines2, _sid = login_and_provision("z", "p", transport=httpx.MockTransport(handler))
    assert ok2 and any("公司数据库" in ln and "之前取回" in ln for ln in lines2)


# ================================================================ 发口令之前查白名单

def test_loopback_is_allowed_but_arbitrary_hosts_are_not():
    assert base_url_allowed("http://127.0.0.1:8630") and base_url_allowed("http://localhost")
    assert base_url_allowed(_BASE)
    assert not base_url_allowed("http://evil.example.com") and not base_url_allowed("")


def test_login_refuses_to_send_the_password_to_an_unlisted_host(tmp_path, monkeypatch):
    """人手改数据盘 auth.yaml 的 base_url 一样能把口令送去别处——发口令之前也要查白名单。"""
    calls: list[str] = []
    monkeypatch.setattr(service.httpx, "post", lambda url, **kw: calls.append(url))
    cfg = {"enabled": True, "base_url": "http://evil.example.com", "cloud_secret": _SECRET,
           "credential_path": str(tmp_path / "c.json")}
    with pytest.raises(service.AuthError, match="授权名单"):
        service.login("zhang3", "pw", cfg)
    assert calls == [], "口令已经发出去了"

    monkeypatch.setattr(service, "load_auth_config",
                        lambda: {"base_url": "http://evil.example.com", "cloud_secret": _SECRET})
    ok, lines, _sid = login_and_provision("zhang3", "pw", transport=httpx.MockTransport(
        lambda r: (calls.append(str(r.url)), httpx.Response(200))[1]))
    assert not ok and "授权名单" in lines[0] and calls == []
    ok2, lines2 = refresh_provision(transport=httpx.MockTransport(
        lambda r: (calls.append(str(r.url)), httpx.Response(200))[1]))
    assert not ok2 and "授权名单" in lines2[0] and calls == []


# ================================================================ login() 的公司校验与凭证

class _Resp:
    def __init__(self, status: int, payload: dict):
        self.status_code = status
        self._payload = payload

    def json(self):
        return self._payload


def test_login_rejects_a_token_from_another_company_and_records_server_id(tmp_path, monkeypatch):
    """CLAUDE.md 说「login() 也校验一次」——这条就是那一次的用例；成功时凭证里要记下 server_id。"""
    cfg = {"enabled": True, "base_url": _BASE, "cloud_secret": _SECRET, "server_id": "jxqc",
           "credential_path": str(tmp_path / "c.json")}
    other = sign_gls1(_SECRET, "李四", "pro", "另一家", _future())
    monkeypatch.setattr(service.httpx, "post",
                        lambda url, **kw: _Resp(200, {"token": "t", "profile": {"server_token": other}}))
    with pytest.raises(service.AuthError, match="另一家公司"):
        service.login("li4", "pw", cfg)
    assert not (tmp_path / "c.json").exists()

    mine = sign_gls1(_SECRET, "张三", "pro", "jxqc", _future())
    monkeypatch.setattr(service.httpx, "post",
                        lambda url, **kw: _Resp(200, {"token": "t", "profile": {"server_token": mine}}))
    who = service.login("zhang3", "pw", cfg)
    assert who.server_id == "jxqc"
    assert json.loads((tmp_path / "c.json").read_text(encoding="utf-8"))["server_id"] == "jxqc"


def test_login_relays_the_servers_reason_when_the_account_is_disabled(tmp_path, monkeypatch):
    """glassauth 的 403 是「账号已停用」不是密码错——被停用的人一直重输密码是折磨。"""
    cfg = {"enabled": True, "base_url": _BASE, "cloud_secret": _SECRET,
           "credential_path": str(tmp_path / "c.json")}
    monkeypatch.setattr(service.httpx, "post", lambda url, **kw: _Resp(403, {"detail": "账号已停用"}))
    with pytest.raises(service.AuthError, match="账号已停用"):
        service.login("zhang3", "pw", cfg)
    monkeypatch.setattr(service, "load_auth_config", lambda: dict(cfg))
    ok, lines, _ = login_and_provision("zhang3", "pw", transport=httpx.MockTransport(
        lambda r: httpx.Response(403, json={"detail": "账号已停用"})))
    assert not ok and lines == ["账号已停用"]


# ================================================================ 校验器的边角

@every_row("value", [".nan", ".inf", "true", "false"])
def test_clamp_rejects_nan_inf_and_booleans(value):
    """`.nan` 能过两道比较然后在 `timedelta(seconds=nan)` 处抛；`true` 是 1 秒。都不是数字，拒。"""
    cfg, why = validate_auth_yaml(_auth_yaml() + f"cache_ttl_s: {value}\n")
    assert cfg is None and "数字" in why


def test_a_local_nan_ttl_does_not_crash_identity(tmp_path):
    """本机文件里手写了 NaN：与「解析不了」同类，不额外限制，**绝不能抛**（抛 = 点了没反应）。"""
    token = sign_gls1(_SECRET, "张三", "pro", "jxqc", _future())
    _write_cred(tmp_path, token=token, saved_at=datetime.now().isoformat(timespec="seconds"))
    cfg = {"enabled": True, "cloud_secret": _SECRET, "cache_ttl_s": math.nan,
           "credential_path": str(tmp_path / "credential.json")}
    assert service.current_identity(cfg).authenticated


def test_data_root_cannot_come_from_the_server(tmp_path, monkeypatch):
    """`data_root` 决定凭证往哪写（credential_path 的第二级）——下发它 = 绕过 credential_path 那条禁令。"""
    cfg, why = validate_auth_yaml(_auth_yaml() + "data_root: \\\\evil\\share\n")
    assert cfg is None and "data_root" in why

    import bll.config as config

    installed = tmp_path / "installed"
    installed.mkdir()
    (installed / "auth.yaml").write_text("enabled: false\n", encoding="utf-8")
    sent = tmp_path / "data" / "config"
    sent.mkdir(parents=True)
    (sent / "auth.yaml").write_text("enabled: true\ncloud_secret: x\nserver_id: jxqc\n"
                                    "data_root: D:/evil\n", encoding="utf-8")
    monkeypatch.setattr(service, "_CONFIG_DIR", installed)
    monkeypatch.setattr(config, "user_config_dir", lambda: sent)
    assert "data_root" not in service.load_auth_config()


def test_an_empty_enabled_value_counts_as_broken(tmp_path, monkeypatch):
    """`enabled:` 后面空着（解析成 None）不是「显式 false」，是坏了——不许滑进单机 admin。"""
    import bll.config as config

    installed = tmp_path / "installed"
    installed.mkdir()
    (installed / "auth.yaml").write_text("enabled: false\n", encoding="utf-8")
    sent = tmp_path / "data" / "config"
    sent.mkdir(parents=True)
    (sent / "auth.yaml").write_text("enabled:\ncloud_secret: x\n", encoding="utf-8")
    monkeypatch.setattr(service, "_CONFIG_DIR", installed)
    monkeypatch.setattr(config, "user_config_dir", lambda: sent)
    conf = service.load_auth_config()
    assert conf.get(service.BROKEN_KEY) and not service.current_identity(conf).authenticated


def test_accept_auth_rejects_a_token_without_a_company_when_the_config_names_one():
    """判据与 save_session 逐字相同；不然 auth.yaml 已经落盘了，save_session 才抛。"""
    from bll.auth.provision import _accept_auth  # noqa: PLC2701

    token = sign_gls1(_SECRET, "张三", "pro", "", _future())
    ok, why = _accept_auth({"cloud_secret": _SECRET, "server_id": "jxqc"}, token)
    assert not ok and "未提供" in why


# ================================================================ 登出与看价门

def test_logout_tells_the_server_best_effort_and_never_fails_on_it(tmp_path, monkeypatch):
    calls: list[tuple[str, str]] = []

    def fake_post(url, **kw):
        calls.append((url, kw.get("headers", {}).get("X-Token", "")))
        raise httpx.ConnectError("down")

    monkeypatch.setattr(service.httpx, "post", fake_post)
    _write_cred(tmp_path, token="x", session="sess-1")
    cfg = {"enabled": True, "base_url": _BASE, "credential_path": str(tmp_path / "credential.json")}
    service.logout(cfg)                               # 远端失败也不抛
    assert calls == [(f"{_BASE}/api/auth/logout", "sess-1")]
    assert not (tmp_path / "credential.json").exists()


def test_price_gate_fails_closed_when_the_auth_module_cannot_import(monkeypatch):
    """导入链坏了 = 状态不明 = 不放行（9ad1457 的承诺，这里才第一次锁住）。"""
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication

    _app = QApplication.instance() or QApplication([])
    from activity.pricing_activity import PricingActivity

    from activity import price_books_panel        # 2026-10-22 价目表搬进设置页：改价盘那道门在这里

    page = PricingActivity()
    monkeypatch.setitem(sys.modules, "bll.auth.service", None)     # import 时抛 ImportError
    assert page._can_see_price() is False and price_books_panel.can_admin() is False   # noqa: SLF001
    assert price_books_panel.can_see_price() is False
    page.deleteLater()
    _app.processEvents()


def test_mysql_access_denied_points_to_relogin_not_to_the_network(monkeypatch):
    """上线日换了 RDS 口令：说「检查网络」会把人往岔路上引，要说口令被拒了。
    2026-09-28 铁律 12：只说原因（口令被拒、多半换过），不再接「到设置页重新登录」。"""
    pymysql = pytest.importorskip("pymysql")
    from bll.store import dbapi

    def deny(**kw):
        raise pymysql.err.OperationalError(1045, "Access denied for user")

    monkeypatch.setattr(dbapi.pymysql, "connect", deny)
    cfg = {"host": "rm-x.mysql.rds.aliyuncs.com", "user": "erpf_app", "password": "old",
           "database": "jxqchrm2026"}
    with pytest.raises(dbapi.DbUnavailable, match="拒绝了这台机器的口令") as got:
        dbapi.connect_mysql(cfg, tables=())
    assert "网络" not in str(got.value) and "设置页" not in str(got.value)
