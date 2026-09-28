# -*- coding: utf-8 -*-
"""「登录公司账号自动取回云存储配置」的护栏（2026-09-06 所有文件上云收尾）。

零联网：httpx.MockTransport 模拟云端。锁：endpoint 白名单（只认阿里云 OSS 地域域名，后缀拼接式
仿冒拒收）、拒占位密钥、拒 enabled:false、整份拒收一个字不落盘、成功文案不含密钥、通用通道行为
与 db.yaml / llm.yaml 一致（登录 → 取 → 校验 → 备份 → 落盘 → 登出）。
"""

from __future__ import annotations

import json

import httpx
import pytest

from bll.auth.oss_provision import connect_object_storage, status_text, validate_oss_yaml

GOOD_YAML = """\
enabled: true
endpoint: oss-cn-beijing.aliyuncs.com
bucket: mzy-erpf-files
access_key_id: LTAIfake0000000000000000
access_key_secret: fake-secret-not-real
key_prefix: erpf/blobs/
signed_url_ttl_s: 900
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
        if request.url.path == "/erpf-private/oss.yaml":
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


def test_happy_path_installs_oss_yaml_without_echoing_secret(fake_home):
    transport, calls = _transport()
    ok, said = connect_object_storage("u1", "pw", transport=transport)
    assert ok, said
    assert "mzy-erpf-files" in said and "oss-cn-beijing.aliyuncs.com" in said
    assert "fake-secret" not in said and "LTAIfake" not in said
    assert (fake_home / "oss.yaml").read_bytes() == GOOD_YAML.encode("utf-8")   # 逐字节保真
    assert ("POST", "/api/auth/logout") in calls


def test_existing_config_gets_backup(fake_home):
    fake_home.mkdir(parents=True)
    (fake_home / "oss.yaml").write_text("enabled: true\n", encoding="utf-8")
    transport, _ = _transport()
    ok, said = connect_object_storage("u1", "pw", transport=transport)
    assert ok and "备份" in said
    assert len(list(fake_home.glob("oss.yaml.*.bak"))) == 1


def test_wrong_password_says_so(fake_home):
    transport, _ = _transport(login_status=401)
    ok, said = connect_object_storage("u1", "bad", transport=transport)
    assert not ok and "账号或密码错误" in said
    assert not (fake_home / "oss.yaml").exists()


def test_foreign_endpoint_rejected_entirely(fake_home):
    evil = GOOD_YAML.replace("oss-cn-beijing.aliyuncs.com", "oss-cn-beijing.aliyuncs.com.evil.cn")
    transport, _ = _transport(config_text=evil)
    ok, said = connect_object_storage("u1", "pw", transport=transport)
    assert not ok and "授权名单" in said
    assert not (fake_home / "oss.yaml").exists()


def test_missing_file_on_server_says_where(fake_home):
    def handler(request):
        if request.url.path == "/api/auth/login":
            return httpx.Response(200, json={"token": "t" * 48})
        return httpx.Response(404)

    ok, said = connect_object_storage("u1", "pw", transport=httpx.MockTransport(handler))
    assert not ok and "云存储配置" in said and "联系管理员" not in said   # 铁律 12：只说原因
    assert "/opt/erpf" not in said          # 服务器私有目录不上屏（0.9.0 放行审）


def test_offline_says_human_words(fake_home):
    def boom(request):
        raise httpx.ConnectError("boom")

    ok, said = connect_object_storage("u1", "pw", transport=httpx.MockTransport(boom))
    assert not ok and "连不上公司服务器" in said


def test_validate_rules():
    assert validate_oss_yaml(GOOD_YAML)[0] is not None
    assert "授权名单" in validate_oss_yaml(
        GOOD_YAML.replace("oss-cn-beijing.aliyuncs.com", "s3.amazonaws.com"))[1]
    assert "占位符" in validate_oss_yaml(
        GOOD_YAML.replace("fake-secret-not-real", "TODO(plant)"))[1]
    assert "占位符" in validate_oss_yaml(GOOD_YAML.replace("bucket: mzy-erpf-files", "bucket: TODO(plant)"))[1]
    assert "enabled" in validate_oss_yaml(GOOD_YAML.replace("enabled: true", "enabled: false"))[1]
    assert "前缀" in validate_oss_yaml(GOOD_YAML.replace("erpf/blobs/", "erpf/../etc/"))[1].replace("..", "")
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
