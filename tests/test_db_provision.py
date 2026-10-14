# -*- coding: utf-8 -*-
"""「登录公司账号自动取回公司数据库连接配置」的护栏（2026-09-05 共库拍板）。

锁：主机白名单（只认阿里云 RDS 地址）、拒 root、拒占位口令、状态文案不含口令、
程序常规配置通道仍拒写 db.yaml。2026-10-04 单份取配置的老路 `connect_company_database` 删，
它那几条经 MockTransport 走一遍的用例随之删；落盘的备份与逐字节保真改由
tests/test_install_private_file.py 直接锁 `provision.install_private_file`，
登录那条路的拒收 / 缺份 / 密码错由 tests/test_auth_provision.py 锁。
"""

from __future__ import annotations

import pytest

from bll.auth.db_provision import (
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


@pytest.fixture
def fake_home(tmp_path, monkeypatch):
    import bll.auth.service as service
    import bll.config as config

    monkeypatch.setattr(config, "user_config_dir", lambda: tmp_path / "config")
    monkeypatch.setattr(service, "load_auth_config",
                        lambda: {"base_url": "http://fake.test", "timeout_s": 5})
    return tmp_path / "config"


def test_validate_rules():
    assert validate_db_yaml(GOOD_YAML)[0] is not None
    assert validate_db_yaml(GOOD_YAML.replace("user: erpf_app", "user: root3"))[0] is None
    assert "管理员账号" in validate_db_yaml(GOOD_YAML.replace("user: erpf_app", "user: root"))[1]
    assert "占位符" in validate_db_yaml(GOOD_YAML.replace("s3cret-not-real", "TODO(plant)"))[1]
    assert "engine" in validate_db_yaml(GOOD_YAML.replace("engine: mysql", "engine: sqlite"))[1]
    assert "表前缀" in validate_db_yaml(GOOD_YAML.replace("table_prefix: erpf_", "table_prefix: Erpf"))[1]
    assert "端口" in validate_db_yaml(GOOD_YAML.replace("port: 3306", "port: abc"))[1]
    assert validate_db_yaml("{{{{")[0] is None
    # 主机不在名单里：整份拒收，原因说「授权名单」（原先由单份取配置的老路那条用例锁着）
    assert "授权名单" in validate_db_yaml(
        GOOD_YAML.replace("rm-2ze0abc123.mysql.rds.aliyuncs.com", "evil.example.com"))[1]
    # 伪装子串不行
    fake = GOOD_YAML.replace("rm-2ze0abc123.mysql.rds.aliyuncs.com",
                             "rm-x.mysql.rds.aliyuncs.com.attacker.cn")
    assert validate_db_yaml(fake)[0] is None


def test_host_allowlist_is_in_code():
    assert host_allowed("rm-abc.mysql.rds.aliyuncs.com")
    assert host_allowed("RM-ABC.MYSQL.RDS.ALIYUNCS.COM")
    # 2026-10-10 明之言测试版那台 RDS：地域夹在中间的写法，原先只认上面那种、会整份拒收
    assert host_allowed("rm-uf6abc.mysql.cn-shanghai.rds.aliyuncs.com")
    # 2026-10-14 若依弃用：过渡期那台若依自建库的 IP 从白名单里删了，下发指向它的配置整份拒收
    assert not host_allowed("112.124.69.234")
    assert not host_allowed(".mysql.rds.aliyuncs.com")     # 光有后缀不算
    assert not host_allowed(".rds.aliyuncs.com")
    assert not host_allowed("mysql.rds.aliyuncs.com.evil.cn")
    assert not host_allowed("rm-x.mysql.cn-shanghai.rds.aliyuncs.com.attacker.cn")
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
