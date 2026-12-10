# -*- coding: utf-8 -*-
"""「登录公司账号自动连接模型服务」的护栏（2026-08-31 拍板）。

重点锁两条安全口径：
1. 两家白名单（DeepSeek/dashscope 官方 https）——服务器被改也不外发订单数据；
2. `_save_yaml` 依旧拒写 llm——取 llm.yaml 是白名单外的专用人工通道，护栏不动。

2026-10-04 单份取配置的老路 `connect_model_service` 删，它那几条经 MockTransport 走一遍的用例
随之删；落盘的备份与逐字节保真（CRLF 不许写成 CRCRLF）改由 tests/test_install_private_file.py
直接锁 `provision.install_private_file`，登录那条路由 tests/test_auth_provision.py 锁。
"""

from __future__ import annotations

import pytest

from bll.auth.llm_provision import validate_llm_yaml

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
    # 别家的地址：整份拒收，原因说「授权名单」（原先由单份取配置的老路那条用例锁着）
    evil = GOOD_YAML.replace("https://dashscope.aliyuncs.com/compatible-mode/v1",
                             "https://evil.example.com/v1", 1)
    bad, why = validate_llm_yaml(evil)
    assert bad is None and "授权名单" in why


def test_save_yaml_guard_untouched():
    """`_WRITABLE` 护栏原样：程序常规配置通道依旧拒写 llm.yaml。"""
    from bll.config import _save_yaml

    with pytest.raises(PermissionError):
        _save_yaml("llm", {"mock": True})
