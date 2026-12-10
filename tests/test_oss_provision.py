# -*- coding: utf-8 -*-
"""「登录公司账号自动取回云存储配置」的护栏（2026-09-06 所有文件上云收尾）。

锁：endpoint 白名单（只认阿里云 OSS 地域域名，后缀拼接式仿冒拒收）、拒占位密钥、
拒 enabled:false、状态文案不含密钥、程序常规配置通道仍拒写 oss.yaml。
2026-10-04 单份取配置的老路 `connect_object_storage` 删，它那几条经 MockTransport 走一遍的用例
随之删；落盘的备份与逐字节保真改由 tests/test_install_private_file.py 直接锁
`provision.install_private_file`，登录那条路由 tests/test_auth_provision.py 锁。
"""

from __future__ import annotations

import pytest

from bll.auth.oss_provision import status_text, validate_oss_yaml

GOOD_YAML = """\
enabled: true
endpoint: oss-cn-beijing.aliyuncs.com
bucket: mzy-erpf-files
access_key_id: LTAIfake0000000000000000
access_key_secret: fake-secret-not-real
key_prefix: erpf/blobs/
signed_url_ttl_s: 900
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
    assert validate_oss_yaml(GOOD_YAML)[0] is not None
    assert "授权名单" in validate_oss_yaml(
        GOOD_YAML.replace("oss-cn-beijing.aliyuncs.com", "s3.amazonaws.com"))[1]
    assert "占位符" in validate_oss_yaml(
        GOOD_YAML.replace("fake-secret-not-real", "TODO(plant)"))[1]
    assert "占位符" in validate_oss_yaml(GOOD_YAML.replace("bucket: mzy-erpf-files", "bucket: TODO(plant)"))[1]
    assert "enabled" in validate_oss_yaml(GOOD_YAML.replace("enabled: true", "enabled: false"))[1]
    assert "前缀" in validate_oss_yaml(GOOD_YAML.replace("erpf/blobs/", "erpf/../etc/"))[1].replace("..", "")
    # 后缀拼接式仿冒（原先由单份取配置的老路那条用例锁着）
    assert "授权名单" in validate_oss_yaml(
        GOOD_YAML.replace("oss-cn-beijing.aliyuncs.com", "oss-cn-beijing.aliyuncs.com.evil.cn"))[1]
    assert validate_oss_yaml("{{{{")[0] is None
    assert validate_oss_yaml("- just\n- a list\n")[0] is None
    # 内网 endpoint 也是阿里云 OSS，允许
    assert validate_oss_yaml(GOOD_YAML.replace("oss-cn-beijing.aliyuncs.com",
                                               "oss-cn-beijing-internal.aliyuncs.com"))[0] is not None


def test_status_text_has_no_secret(monkeypatch):
    import bll.config as config

    monkeypatch.setattr(config, "load_oss_config", lambda: {
        "enabled": True, "endpoint": "oss-cn-beijing.aliyuncs.com", "bucket": "b1",
        "access_key_id": "LTAIxyz", "access_key_secret": "verysecret"})
    text = status_text()
    assert "b1" in text and "oss-cn-beijing.aliyuncs.com" in text
    assert "verysecret" not in text and "LTAIxyz" not in text
    monkeypatch.setattr(config, "load_oss_config", lambda: {"bucket": "TODO(plant)"})
    assert "未启用" in status_text()


def test_save_yaml_guard_still_refuses_oss(fake_home):
    """oss.yaml 含密钥：程序常规配置通道依旧不许写它。"""
    from bll.config import _save_yaml

    with pytest.raises(PermissionError):
        _save_yaml("oss", {"enabled": True})
