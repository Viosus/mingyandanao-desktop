# -*- coding: utf-8 -*-
"""「登录公司账号自动连接模型服务」的护栏（2026-08-31 拍板）。

零联网：httpx.MockTransport 模拟云端。重点锁两条安全口径：
1. 两家白名单（DeepSeek/dashscope 官方 https）——服务器被改也不外发订单数据；
2. `_save_yaml` 依旧拒写 llm——本模块是白名单外的专用人工通道，护栏不动。
"""

from __future__ import annotations

import json

import httpx
import pytest

from bll.auth.llm_provision import (connect_model_service, validate_llm_yaml)

GOOD_YAML = """\
mock: false
text:
  provider: dashscope
  base_url: https://dashscope.aliyuncs.com/compatible-mode/v1
  model: qwen-plus
  api_key: sk-test-not-real
vision:
  provider: dashscope
  base_url: https://dashscope.aliyuncs.com/compatible-mode/v1
  model: qwen-vl-max
  api_key: sk-test-not-real
"""


def _transport(config_text=GOOD_YAML, login_status=200):
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path))
        if request.url.path == "/api/auth/login":
            if login_status != 200:
                return httpx.Response(login_status,
                                      json={"detail": "账号或密码错误"})
            assert json.loads(request.content)["client"] == "desktop"
            return httpx.Response(200, json={"token": "t" * 48, "profile": {}})
        if request.url.path == "/erpf-private/llm.yaml":
            assert request.headers.get("X-Token") == "t" * 48
            return httpx.Response(200, text=config_text)
        if request.url.path == "/api/auth/logout":
            return httpx.Response(200, json={"status": "ok"})
        return httpx.Response(404)

    return httpx.MockTransport(handler), calls


@pytest.fixture
def fake_home(tmp_path, monkeypatch):
    """把 user_config_dir 指到临时目录，账号服务地址指到假地址。"""
    import bll.auth.service as service
    import bll.config as config

    monkeypatch.setattr(config, "user_config_dir", lambda: tmp_path / "config")
    monkeypatch.setattr(service, "load_auth_config",
                        lambda: {"base_url": "http://fake.test", "timeout_s": 5})
    return tmp_path / "config"


def test_happy_path_installs_config(fake_home):
    transport, calls = _transport()
    ok, said = connect_model_service("u1", "pw", transport=transport)
    assert ok, said
    assert "qwen-plus" in said and "qwen-vl-max" in said
    # 字节级比对：Windows 换行翻译写坏文件的 bug 在真机往返测试里抓到过
    assert (fake_home / "llm.yaml").read_bytes() == GOOD_YAML.encode("utf-8")
    assert ("POST", "/api/auth/logout") in calls          # 用完即登出


def test_existing_config_gets_backup(fake_home):
    fake_home.mkdir(parents=True)
    (fake_home / "llm.yaml").write_text("mock: true\n", encoding="utf-8")
    transport, _ = _transport()
    ok, said = connect_model_service("u1", "pw", transport=transport)
    assert ok and "备份" in said
    baks = list(fake_home.glob("llm.yaml.*.bak"))
    assert len(baks) == 1
    assert baks[0].read_text(encoding="utf-8") == "mock: true\n"


def test_wrong_password_says_so(fake_home):
    transport, _ = _transport(login_status=401)
    ok, said = connect_model_service("u1", "bad", transport=transport)
    assert not ok and "账号或密码错误" in said
    assert not (fake_home / "llm.yaml").exists()


def test_foreign_host_rejected_entirely(fake_home):
    evil = GOOD_YAML.replace("https://dashscope.aliyuncs.com/compatible-mode/v1",
                             "https://evil.example.com/v1", 1)
    transport, _ = _transport(config_text=evil)
    ok, said = connect_model_service("u1", "pw", transport=transport)
    assert not ok and "授权名单" in said
    assert not (fake_home / "llm.yaml").exists()          # 整份拒收，一个字不落盘


def test_validate_rules():
    ok, _ = validate_llm_yaml(GOOD_YAML)
    assert ok is not None
    # http（非 https）不行——密钥和订单数据不能明文跑公网
    bad, why = validate_llm_yaml(GOOD_YAML.replace("https://", "http://"))
    assert bad is None and "授权名单" in why
    # 伪装子串不行：evil-dashscope.aliyuncs.com.attacker.cn
    fake = GOOD_YAML.replace("dashscope.aliyuncs.com/compatible-mode/v1",
                             "dashscope.aliyuncs.com.attacker.cn/v1")
    assert validate_llm_yaml(fake)[0] is None
    # mock 配置不像正式配置
    assert validate_llm_yaml(GOOD_YAML.replace("mock: false", "mock: true"))[0] is None
    # 占位 key 拒收
    assert validate_llm_yaml(GOOD_YAML.replace("sk-test-not-real", "TODO(plant)"))[0] is None
    # 不是 yaml
    assert validate_llm_yaml("{{{{")[0] is None


def test_save_yaml_guard_untouched():
    """`_WRITABLE` 护栏原样：程序常规配置通道依旧拒写 llm.yaml。"""
    from bll.config import _save_yaml

    with pytest.raises(PermissionError):
        _save_yaml("llm", {"mock": True})


def test_offline_says_human_words(fake_home):
    def boom(request):
        raise httpx.ConnectError("boom")

    ok, said = connect_model_service(
        "u1", "pw", transport=httpx.MockTransport(boom))
    assert not ok and "连不上公司服务器" in said
