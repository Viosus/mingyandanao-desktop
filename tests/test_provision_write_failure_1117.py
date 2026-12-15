# -*- coding: utf-8 -*-
"""取配置时存不进本机：说出是哪一份、存在哪、为什么；被占着 / 只读的再试几次（2026-11-17）。

用户：「不管怎么样都显示取配置时出错了」。那台电脑换公司登录，每次都停在第一份要真写进本机的配置上，
界面上只有一句「取配置时出错了。」——不说是哪一份、也不说原因（原因只在运行记录里），在服务器这头查不出来。
钉住的口径：
- 某一份存不进本机：那一行写「X：存不进这台电脑的数据目录（路径）：原因。」，登录照旧不算成；
- 换上新文件那一下碰上「没权限」：杀毒软件 / 同步盘占着的再试几次，本机那份被标成只读的先放开再换；
- 盘本身的毛病（损坏、没准备好、读写错、写保护）说盘的事，不说成「没有权限」
  （Windows 把这几种都映射成 PermissionError）。
零联网：httpx.MockTransport 模拟云端。
"""

from __future__ import annotations

import json
import os
import stat
from datetime import datetime, timedelta

import httpx
import pytest

from bll.auth import provision
from bll.auth.provision import install_private_file, login_and_provision
from tests.every_row import every_row

_SECRET = "secret-of-company-a"
_BASE = "http://106.15.230.133"


def _auth_text(sid: str = "jxqc") -> str:
    return (f"enabled: true\nserver_id: {sid}\ncloud_secret: {_SECRET}\nbase_url: {_BASE}\n"
            "cache_ttl_s: 604800\ntimeout_s: 10\n")


def _gls1(sid: str = "jxqc") -> str:
    from bll.auth.tokens import sign_gls1

    exp = (datetime.now() + timedelta(days=30)).isoformat(timespec="seconds")
    return sign_gls1(_SECRET, "张三", "admin", sid, exp)


@pytest.fixture
def cfg_dir(tmp_path, monkeypatch):
    import bll.auth.service as service
    import bll.config as config

    d = tmp_path / "config"
    d.mkdir()
    monkeypatch.setattr(config, "user_config_dir", lambda: d)
    (d / "auth.yaml").write_text(_auth_text().replace("timeout_s: 10", "timeout_s: 9"), encoding="utf-8")
    monkeypatch.setattr(service, "load_auth_config", lambda: {
        "enabled": True, "base_url": _BASE, "timeout_s": 5, "server_id": "jxqc", "cloud_secret": _SECRET,
        "credential_path": str(tmp_path / "credential.json")})
    monkeypatch.setattr("bll.auth.db_provision.validate_db_yaml", lambda t: ({"engine": "mysql"}, ""))
    monkeypatch.setattr(provision, "_REPLACE_WAIT_S", 0.0)
    return d


def _server():
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/api/auth/login":
            return httpx.Response(200, json={"token": "s" * 40, "profile": {"server_token": _gls1()}})
        if path == "/erpf-private/auth.yaml":
            return httpx.Response(200, text=_auth_text())
        if path == "/erpf-private/db.yaml":
            return httpx.Response(200, text="engine: mysql\nhost: h\n")
        return httpx.Response(404)

    return httpx.MockTransport(handler)


def test_a_file_that_cannot_be_written_says_which_where_and_why(cfg_dir, monkeypatch):
    def refuse(_text, _name):
        raise PermissionError(13, "Permission denied", str(cfg_dir / "auth.yaml"))

    monkeypatch.setattr(provision, "install_private_file", refuse)
    ok, lines, _sid = login_and_provision("zhang3", "pw", transport=_server())
    assert not ok
    said = lines[-1]
    assert said.startswith("账号配置：存不进这台电脑的数据目录")
    assert str(cfg_dir) in said, "说出存在哪个文件夹"
    assert "没有权限" in said
    assert "取配置时出错了。" not in lines
    assert "Errno" not in said and "PermissionError" not in said


def test_refresh_says_the_same_line(cfg_dir, monkeypatch, tmp_path):
    from bll.auth.provision import refresh_provision

    (tmp_path / "credential.json").write_text(json.dumps({"session_token": "s" * 40, "server_id": "jxqc",
                                                          "token": _gls1()}), encoding="utf-8")

    def refuse(_text, _name):
        raise OSError(5, "I/O error")

    monkeypatch.setattr(provision, "install_private_file", refuse)
    ok, lines = refresh_provision(transport=_server())
    assert not ok
    assert lines[-1].startswith("账号配置：存不进这台电脑的数据目录")


def test_a_briefly_locked_target_is_retried(cfg_dir, monkeypatch):
    real = os.replace
    calls = {"n": 0}

    def flaky(src, dst):
        calls["n"] += 1
        if calls["n"] <= 2:
            raise PermissionError(13, "being used by another process")
        return real(src, dst)

    monkeypatch.setattr(provision.os, "replace", flaky)
    target, _backed = install_private_file(_auth_text(), "auth.yaml")
    assert calls["n"] == 3
    assert target.read_text(encoding="utf-8") == _auth_text()
    assert not (cfg_dir / "auth.yaml.tmp").exists()


def test_a_read_only_target_is_released_before_replacing(cfg_dir):
    os.chmod(cfg_dir / "auth.yaml", stat.S_IREAD)
    target, _backed = install_private_file(_auth_text(), "auth.yaml")
    assert target.read_text(encoding="utf-8") == _auth_text()


def test_giving_up_leaves_no_temp_file_behind(cfg_dir, monkeypatch):
    def never(_src, _dst):
        raise PermissionError(13, "denied")

    monkeypatch.setattr(provision.os, "replace", never)
    with pytest.raises(PermissionError):
        install_private_file(_auth_text(), "auth.yaml")
    assert not (cfg_dir / "auth.yaml.tmp").exists()


@every_row("winerror, said", [
    (1392, "损坏"), (21, "没有准备好"), (23, "读写出错"), (1117, "读写出错"), (19, "只读"),
    (206, "路径太长"), (225, "杀毒软件"),
])
def test_disk_level_failures_are_not_called_a_permission_problem(winerror, said):
    from bll.errtext import said as say

    class Err(PermissionError):
        pass

    exc = Err(13, "raw")
    exc.winerror = winerror
    text = say(exc)
    assert said in text and "没有权限" not in text
