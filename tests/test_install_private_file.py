# -*- coding: utf-8 -*-
"""下发配置落盘那一步（`provision.install_private_file`）与一次登录取配置的断网那条路。

2026-10-04 从三份老用例搬过来：「旧文件先备份成 `<名>.<时间戳>.bak`」与「服务器给什么字节
落什么字节」原先只由 `connect_company_database` / `connect_model_service` /
`connect_object_storage` 那三条单份取配置的老路间接锁着（tests/test_db_provision.py、
test_llm_provision.py、test_oss_provision.py 的 happy_path / existing_config_gets_backup）。
那三条老路 2026-09-13 登录合一之后生产代码零调用，而且绕过 base_url 白名单、`_accept_auth`
与公司校验，这一轮删掉；删之前先把它们**唯一**锁着的真实行为搬到真正在用的
`install_private_file` 上，并补上 `login_and_provision` 断网那条一直没有用例的路。

零联网：httpx.MockTransport 模拟云端。
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta

import httpx
import pytest

from bll.auth.provision import install_private_file, login_and_provision

_SECRET = "company-secret-not-real"
_BASE = "http://106.15.230.133"


@pytest.fixture
def home(tmp_path, monkeypatch):
    """可写配置目录与凭证路径都指到 tmp_path，绝不碰开发机。"""
    import bll.auth.service as service
    import bll.config as config

    monkeypatch.setattr(config, "user_config_dir", lambda: tmp_path / "config")
    monkeypatch.setattr(service, "load_auth_config",
                        lambda: {"base_url": _BASE, "timeout_s": 5,
                                 "cloud_secret": _SECRET, "server_id": "jxqc",
                                 "credential_path": str(tmp_path / "credential.json")})
    return tmp_path


# ================================================================ install_private_file

@pytest.mark.parametrize("text", [
    "engine: mysql\nhost: rm-x.mysql.rds.aliyuncs.com\n",
    # Windows 换行翻译会把 CRLF 写成 CRCRLF（2026-08-31 真机抓到）：服务器给 CRLF 就落 CRLF
    "mock: false\r\ntext:\r\n  model: qwen-plus\r\n",
    "name: \"某某玻璃科技有限公司\"\n",
])
def test_the_file_lands_byte_exact(home, text):
    target, backed = install_private_file(text, "db.yaml")
    assert target == home / "config" / "db.yaml"
    assert target.read_bytes() == text.encode("utf-8")
    assert backed == ""                                   # 之前没有，不该说备份过
    assert not list((home / "config").glob("*.tmp")), "临时文件要换成正本，不许留着"


def test_an_existing_file_is_backed_up_before_it_is_replaced(home):
    cfg_dir = home / "config"
    cfg_dir.mkdir(parents=True)
    (cfg_dir / "llm.yaml").write_bytes(b"mock: true\r\n")

    target, backed = install_private_file("mock: false\n", "llm.yaml")

    baks = list(cfg_dir.glob("llm.yaml.*.bak"))
    assert len(baks) == 1
    assert baks[0].read_bytes() == b"mock: true\r\n", "备份要逐字节是旧的那一份"
    assert baks[0].name in backed and "备份" in backed
    assert target.read_bytes() == b"mock: false\n"


def test_a_second_install_backs_up_the_first_one(home):
    """连着取两次：第二次备份的是第一次落下的那份，不是更早的。"""
    install_private_file("v: 1\n", "oss.yaml")
    _target, backed = install_private_file("v: 2\n", "oss.yaml")
    baks = list((home / "config").glob("oss.yaml.*.bak"))
    assert len(baks) == 1 and baks[0].read_bytes() == b"v: 1\n"
    assert "备份" in backed
    assert (home / "config" / "oss.yaml").read_bytes() == b"v: 2\n"


# ================================================================ 经登录那条路落盘

def _sign(username: str, server_id: str) -> str:
    from bll.auth.tokens import sign_gls1

    expires = (datetime.now() + timedelta(days=30)).isoformat(timespec="seconds")
    return sign_gls1(_SECRET, username, "admin", server_id, expires)


_AUTH_YAML = (f"enabled: true\nserver_id: jxqc\ncloud_secret: {_SECRET}\n"
              f"base_url: {_BASE}\ncache_ttl_s: 604800\ntimeout_s: 10\n")
_DB_YAML = "engine: mysql\r\nhost: rm-2ze0abc123.mysql.rds.aliyuncs.com\r\n"


def _server(*, fail_on: str = ""):
    """会发令牌、会给 auth.yaml 与 db.yaml 的假服务器；`fail_on` 那个路径当场断网。"""
    bodies = {"/erpf-private/auth.yaml": _AUTH_YAML, "/erpf-private/db.yaml": _DB_YAML}
    seen: list[str] = []
    # 请求长什么样也记下来：登录体带 client=desktop、取配置带 X-Token=会话令牌，
    # 原先只由删掉的那三条老路的用例锁着，搬到真正在用的登录这条路上
    seen_login: list[dict] = []
    seen_tokens: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        seen.append(path)
        if path == fail_on:
            raise httpx.ConnectError("boom")
        if path == "/api/auth/login":
            seen_login.append(json.loads(request.content))
            return httpx.Response(200, json={"token": "s" * 40,
                                             "profile": {"server_token": _sign("zhang3", "jxqc")}})
        if path.startswith("/erpf-private/"):
            seen_tokens[path] = request.headers.get("X-Token", "")
        if path in bodies:
            return httpx.Response(200, text=bodies[path])
        return httpx.Response(404)

    _LAST["login"] = seen_login
    _LAST["tokens"] = seen_tokens
    return httpx.MockTransport(handler), seen


_LAST: dict = {}     # 最近一次 `_server()` 记下的请求长相


def test_login_backs_up_the_old_file_and_lands_the_new_one_byte_exact(home, monkeypatch):
    monkeypatch.setattr("bll.auth.db_provision.validate_db_yaml", lambda t: ({"engine": "mysql"}, ""))
    cfg_dir = home / "config"
    cfg_dir.mkdir(parents=True)
    (cfg_dir / "db.yaml").write_text("engine: mysql\nhost: old\n", encoding="utf-8")

    transport, _seen = _server()
    ok, lines, sid = login_and_provision("zhang3", "pw", transport=transport)

    assert ok and sid == "jxqc"
    assert (cfg_dir / "db.yaml").read_bytes() == _DB_YAML.encode("utf-8")
    baks = list(cfg_dir.glob("db.yaml.*.bak"))
    assert len(baks) == 1 and baks[0].read_text(encoding="utf-8") == "engine: mysql\nhost: old\n"
    said = next(line for line in lines if line.startswith("公司数据库："))
    assert said.startswith("公司数据库：已取回并存到本机") and baks[0].name in said


def test_login_says_it_is_the_desktop_and_fetches_with_the_session_token(home, monkeypatch):
    """登录体带 client=desktop（glassauth 按它发桌面端会话），每份配置都带 X-Token=会话令牌。

    这两条原先只锁在删掉的 `fetch_private_file` 那条老路上，搬到真正在用的登录这条路。"""
    monkeypatch.setattr("bll.auth.db_provision.validate_db_yaml", lambda t: ({"engine": "mysql"}, ""))
    transport, seen = _server()
    ok, _lines, _sid = login_and_provision("zhang3", "pw", transport=transport)

    assert ok
    assert len(_LAST["login"]) == 1
    body = _LAST["login"][0]
    assert body["client"] == "desktop"
    assert body["username"] == "zhang3" and body["password"] == "pw"
    fetched = [p for p in seen if p.startswith("/erpf-private/")]
    assert fetched, "一份配置都没去取"
    assert set(_LAST["tokens"]) == set(fetched)
    assert all(tok == "s" * 40 for tok in _LAST["tokens"].values())


def test_login_while_offline_says_so_and_lands_nothing(home):
    """连登录那一下都发不出去：一行「连不上公司服务器。」，不落盘、不留凭证。"""
    transport, _seen = _server(fail_on="/api/auth/login")
    ok, lines, sid = login_and_provision("zhang3", "pw", transport=transport)
    assert ok is False and sid == ""
    assert lines == ["连不上公司服务器。"]
    assert not (home / "config").exists() or not list((home / "config").iterdir())
    assert not (home / "credential.json").exists()


def test_losing_the_network_midway_keeps_what_was_said_and_saves_no_session(home):
    """取到一半断网：已经取回的那几行照说，末尾一句「连不上公司服务器。」，凭证不存
    （配置就位了才存凭证——别留一个「登录了但没配置」的半成品）。"""
    transport, seen = _server(fail_on="/erpf-private/db.yaml")
    ok, lines, sid = login_and_provision("zhang3", "pw", transport=transport)
    assert ok is False and sid == "jxqc"
    assert lines[-1] == "连不上公司服务器。"
    assert lines[0].startswith("账号配置：已取回并存到本机")
    assert "/erpf-private/oss.yaml" not in seen
    assert not (home / "credential.json").exists()
    assert "/api/auth/logout" not in seen
    assert json.dumps(lines, ensure_ascii=False).count("连不上") == 1


def test_only_the_newest_backup_is_kept(home):
    """备份里是口令与密钥：只留最近一份，手工起名的不碰（2026-11-09 安全评估 B7）。"""
    cfg = home / "config"
    cfg.mkdir(parents=True)
    for stamp in ("20261101-080000", "20261102-080000", "20261103-080000"):
        (cfg / f"db.yaml.{stamp}.bak").write_text("old", encoding="utf-8")
    (cfg / "db.yaml.20261001-080000-before-switch.bak").write_text("mine", encoding="utf-8")
    (cfg / "oss.yaml.20261101-080000.bak").write_text("other file", encoding="utf-8")
    (cfg / "db.yaml").write_text("v1", encoding="utf-8")

    _target, backed = install_private_file("v2", "db.yaml")

    left = sorted(p.name for p in cfg.iterdir())
    newest = [n for n in left if n.startswith("db.yaml.") and n.endswith(".bak") and "before" not in n]
    assert len(newest) == 1 and newest[0] in backed
    assert (cfg / newest[0]).read_text(encoding="utf-8") == "v1"
    assert "db.yaml.20261001-080000-before-switch.bak" in left        # 手工起名的留着
    assert "oss.yaml.20261101-080000.bak" in left                     # 别的文件的不碰
    assert (cfg / "db.yaml").read_text(encoding="utf-8") == "v2"


def test_the_backup_just_written_survives_a_clock_that_is_behind(home):
    """数据盘从别的时区搬来、时钟拨回过：旧备份的名字排在后面，删的也不许是刚写的那一份（同日复核）。"""
    cfg = home / "config"
    cfg.mkdir(parents=True)
    (cfg / "db.yaml.20991231-235959.bak").write_text("from the future", encoding="utf-8")
    (cfg / "db.yaml").write_text("v1", encoding="utf-8")

    _target, backed = install_private_file("v2", "db.yaml")

    left = sorted(p.name for p in cfg.iterdir() if p.name.endswith(".bak"))
    assert len(left) == 1 and left[0] in backed
    assert (cfg / left[0]).read_text(encoding="utf-8") == "v1"


def test_an_identical_download_leaves_everything_as_it_was(home):
    """下发的与本机一字不差：不备份、不重写，上一版那份备份照留（原先一次例行刷新就把它换成了现在这份的复制品）。"""
    cfg = home / "config"
    cfg.mkdir(parents=True)
    (cfg / "db.yaml.20261101-080000.bak").write_text("v0", encoding="utf-8")
    (cfg / "db.yaml").write_bytes("v1：中文\n".encode("utf-8"))

    _target, backed = install_private_file("v1：中文\n", "db.yaml")

    assert backed == ""
    assert sorted(p.name for p in cfg.iterdir()) == ["db.yaml", "db.yaml.20261101-080000.bak"]
    assert (cfg / "db.yaml.20261101-080000.bak").read_text(encoding="utf-8") == "v0"
