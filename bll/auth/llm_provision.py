# -*- coding: utf-8 -*-
"""登录公司账号，自动拉取模型配置（2026-08-31 用户拍板）。

拍板原话：「所有人下完了都同一个百炼和 deepseek」——安装包公开挂在网页上，
密钥绝不能打进去（有过两次泄漏事故，test_packaging 锁着）。所以密钥集中放在
公司云服务器的私有目录（/opt/erpf/private/llm.yaml，不在公开下载区），
由 nginx auth_request 经统一账号服务（glassauth 8630）校验登录 token 后才放行。
装好的应用在设置页「大模型」一栏登录公司账号，配置自动落到本机数据盘。
换密钥只改服务器那一份，各机重新登录一次就拿到新的。

与 `_WRITABLE` 白名单的关系（重要，别误删护栏）：
`bll/config.py` 的 `_save_yaml` 依旧拒写 llm.yaml——那道闸防的是密钥经由
界面状态、AI 工具、日志或误操作外泄。本模块是**白名单外的专用通道**：
只有设置页那颗按钮（人工输入账号密码）能走到这里，AI 工具够不着，
写盘前先备份旧文件，全程不打印不记录任何密钥内容。

数据口径护栏（2026-08-26 拍板，不得放宽）：服务器下发的配置里，text/vision
的 base_url 必须是 DeepSeek / 阿里 dashscope 两家的官方 https 域名，
其他一律整份拒收——就算服务器被改了，客户端也不会把订单数据发去别家。
这份白名单故意写死在代码里（配置可改的白名单等于没有白名单）。

2026-10-04：单份取配置的老路 `connect_model_service`（与只有它用的登录 / 登出路径常量）删——
2026-09-13 登录合一起生产零调用，且不查 base_url 白名单、不做 `_accept_auth` 与公司校验。
取 llm.yaml 只走 `provision.login_and_provision` / `refresh_provision`（备份与原子落盘在
`provision.install_private_file`），本模块只剩校验器 `validate_llm_yaml` 与两家白名单。
"""

from __future__ import annotations

from urllib.parse import urlparse

import yaml

#: 仅此两家（2026-08-26 拍板留档于 config/llm.example.yaml 头部 ⚠ 块）
_ALLOWED_HOSTS = ("api.deepseek.com", "dashscope.aliyuncs.com")


def _host_allowed(base_url: str) -> bool:
    try:
        u = urlparse(str(base_url))
    except ValueError:
        return False
    if u.scheme != "https" or not u.hostname:
        return False
    host = u.hostname.lower()
    return any(host == h or host.endswith("." + h) for h in _ALLOWED_HOSTS)


def validate_llm_yaml(text: str) -> tuple[dict | None, str]:
    """校验服务器下发的模型配置。不合规整份拒收，理由用中文说清。"""
    try:
        cfg = yaml.safe_load(text)
    except yaml.YAMLError:
        return None, "服务器下发的内容不是合法的配置格式，已拒收。"
    if not isinstance(cfg, dict):
        return None, "服务器下发的内容不是配置文件，已拒收。"
    if cfg.get("mock"):
        return None, "服务器下发的配置是演示模式（mock），不像正式配置，已拒收。"
    for section in ("text", "vision"):
        seg = cfg.get(section)
        if not isinstance(seg, dict):
            return None, f"配置里缺 {section} 段，已拒收。"
        key = str(seg.get("api_key") or "")
        if not key or key.startswith("TODO"):
            return None, f"{section} 段的 API key 是空的或占位符，已拒收。"
        base = str(seg.get("base_url") or "")
        if not _host_allowed(base):
            return None, (f"{section} 段的服务地址不在授权名单里"
                          "（只允许 DeepSeek 与阿里 dashscope 官方 https 地址），"
                          "整份配置已拒收。")
        if not str(seg.get("model") or ""):
            return None, f"{section} 段没写模型名，已拒收。"
    return cfg, ""
