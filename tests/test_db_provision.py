# -*- coding: utf-8 -*-
"""「登录公司账号自动取回公司数据库连接配置」的护栏（2026-09-05 共库拍板）。

零联网：httpx.MockTransport 模拟云端。锁：主机白名单（只认阿里云 RDS 地址）、拒 root、
拒占位口令、整份拒收一个字不落盘、成功文案不含口令、通用通道对 llm.yaml 逐字节不变。
"""

from __future__ import annotations

import json

import httpx
import pytest

from bll.auth.db_provision import (
    connect_company_database,
    host_allowed,
    status_text,
    validate_db_yaml,
)

GOOD_YAML = """\
engine: mysql
host: rm-2ze0abc123.mysql.rds.aliyuncs.com
port: 3306
database: jxqchrm2026
user: erpf_app
password: s3cret-not-real
table_prefix: erpf_
ssl: true
"""


def _transport(config_text=GOOD_YAML, login_status=200):
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path))
        if request.url.path == "/api/auth/login":
            if login_status != 200:
                return httpx.Response(login_status, json={"detail": "账号或密码错误"})
            assert json.loads(request.content)["client"] == "desktop"
            return httpx.Response(200, json={"token": "t" * 48, "profile": {}})
        if request.url.path == "/erpf-private/db.yaml":
            assert request.headers.get("X-Token") == "t" * 48
            return httpx.Response(200, text=config_text)
        if request.url.path == "/api/auth/logout":
            return httpx.Response(200, json={"status": "ok"})
        return httpx.Response(404)

    return httpx.MockTransport(handler), calls


@pytest.fixture
def fake_home(tmp_path, monkeypatch):
    import bll.auth.service as service
    import bll.config as config

    monkeypatch.setattr(config, "user_config_dir", lambda: tmp_path / "config")
    monkeypatch.setattr(service, "load_auth_config",
                        lambda: {"base_url": "http://fake.test", "timeout_s": 5})
    return tmp_path / "config"


def test_happy_path_installs_db_yaml_without_echoing_password(fake_home):
    transport, calls = _transport()
    ok, said = connect_company_database("u1", "pw", transport=transport)
    assert ok, said
    assert "rm-2ze0abc123.mysql.rds.aliyuncs.com" in said and "erpf_app" in said
    assert "s3cret" not in said
    assert (fake_home / "db.yaml").read_bytes() == GOOD_YAML.encode("utf-8")   # 逐字节保真
    assert ("POST", "/api/auth/logout") in calls


def test_existing_config_gets_backup(fake_home):
    fake_home.mkdir(parents=True)
    (fake_home / "db.yaml").write_text("engine: mysql\n", encoding="utf-8")
    transport, _ = _transport()
    ok, said = connect_company_database("u1", "pw", transport=transport)
    assert ok and "备份" in said
    assert len(list(fake_home.glob("db.yaml.*.bak"))) == 1


def test_wrong_password_says_so(fake_home):
    transport, _ = _transport(login_status=401)
    ok, said = connect_company_database("u1", "bad", transport=transport)
    assert not ok and "账号或密码错误" in said
    assert not (fake_home / "db.yaml").exists()


def test_foreign_host_rejected_entirely(fake_home):
    evil = GOOD_YAML.replace("rm-2ze0abc123.mysql.rds.aliyuncs.com", "evil.example.com")
    transport, _ = _transport(config_text=evil)
    ok, said = connect_company_database("u1", "pw", transport=transport)
    assert not ok and "授权名单" in said
    assert not (fake_home / "db.yaml").exists()


def test_missing_file_on_server_says_where(fake_home):
    def handler(request):
        if request.url.path == "/api/auth/login":
            return httpx.Response(200, json={"token": "t" * 48})
        return httpx.Response(404)

    ok, said = connect_company_database("u1", "pw", transport=httpx.MockTransport(handler))
    assert not ok and "数据库连接配置" in said and "联系管理员" not in said   # 铁律 12：只说原因
    assert "/opt/erpf" not in said          # 服务器私有目录不上屏（0.9.0 放行审）


def test_offline_says_human_words(fake_home):
    def boom(request):
        raise httpx.ConnectError("boom")

    ok, said = connect_company_database("u1", "pw", transport=httpx.MockTransport(boom))
    assert not ok and "连不上公司服务器" in said


def test_validate_rules():
    assert validate_db_yaml(GOOD_YAML)[0] is not None
    assert validate_db_yaml(GOOD_YAML.replace("user: erpf_app", "user: root3"))[0] is None
    assert "管理员账号" in validate_db_yaml(GOOD_YAML.replace("user: erpf_app", "user: root"))[1]
    assert "占位符" in validate_db_yaml(GOOD_YAML.replace("s3cret-not-real", "TODO(plant)"))[1]
    assert "engine" in validate_db_yaml(GOOD_YAML.replace("engine: mysql", "engine: sqlite"))[1]
    assert "表前缀" in validate_db_yaml(GOOD_YAML.replace("table_prefix: erpf_", "table_prefix: Erpf"))[1]
    assert "端口" in validate_db_yaml(GOOD_YAML.replace("port: 3306", "port: abc"))[1]
    assert validate_db_yaml("{{{{")[0] is None
    # 伪装子串不行
    fake = GOOD_YAML.replace("rm-2ze0abc123.mysql.rds.aliyuncs.com",
                             "rm-x.mysql.rds.aliyuncs.com.attacker.cn")
    assert validate_db_yaml(fake)[0] is None


def test_host_allowlist_is_in_code():
    assert host_allowed("rm-abc.mysql.rds.aliyuncs.com")
    assert host_allowed("RM-ABC.MYSQL.RDS.ALIYUNCS.COM")
    assert host_allowed("112.124.69.234")                 # 过渡期的自建库
    assert not host_allowed(".mysql.rds.aliyuncs.com")     # 光有后缀不算
    assert not host_allowed("mysql.rds.aliyuncs.com.evil.cn")
    assert not host_allowed("") and not host_allowed("localhost")


def test_status_text_reflects_engine(monkeypatch):
    import bll.config as config

    monkeypatch.setattr(config, "load_db_config", lambda: {"engine": "sqlite"})
    assert "单机 SQLite" in status_text()
    monkeypatch.setattr(config, "load_db_config",
                        lambda: {"engine": "mysql", "host": "rm-x.mysql.rds.aliyuncs.com",
                                 "database": "jxqchrm2026", "user": "erpf_app", "password": "p"})
    text = status_text()
    assert "rm-x.mysql.rds.aliyuncs.com" in text and "erpf_app" in text and "p" not in text.split("账号")[1][:1]


def test_save_yaml_guard_still_refuses_db(fake_home):
    """db.yaml 含口令：程序常规配置通道依旧不许写它。"""
    from bll.config import _save_yaml

    with pytest.raises(PermissionError):
        _save_yaml("db", {"engine": "mysql"})
