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
"""

from __future__ import annotations

import os
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

import httpx
import yaml

#: 仅此两家（2026-08-26 拍板留档于 config/llm.example.yaml 头部 ⚠ 块）
_ALLOWED_HOSTS = ("api.deepseek.com", "dashscope.aliyuncs.com")

_FETCH_PATH = "/erpf-private/llm.yaml"
_LOGIN_PATH = "/api/auth/login"
_LOGOUT_PATH = "/api/auth/logout"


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
                          "整份配置已拒收——请联系管理员核对服务器上的配置。")
        if not str(seg.get("model") or ""):
            return None, f"{section} 段没写模型名，已拒收。"
    return cfg, ""


def _install(raw_text: str) -> tuple[Path, str]:
    """落到 <data_root>/config/llm.yaml（查找顺序里的最高优先级）。先备份后原子写。"""
    from bll.config import user_config_dir

    target = user_config_dir() / "llm.yaml"
    target.parent.mkdir(parents=True, exist_ok=True)
    backed = ""
    if target.is_file():
        bak = target.with_name(f"llm.yaml.{datetime.now():%Y%m%d-%H%M%S}.bak")
        bak.write_bytes(target.read_bytes())
        backed = f"（原配置已备份为 {bak.name}）"
    tmp = target.with_name(target.name + ".tmp")
    # newline=""：服务器给什么字节就落什么字节——Windows 默认的换行翻译会把
    # CRLF 写成 CRCRLF（2026-08-31 真机往返测试抓到的），配置文件必须逐字节保真
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        f.write(raw_text)
    os.replace(tmp, target)
    try:
        os.chmod(target, 0o600)
    except OSError:
        pass
    return target, backed


def connect_model_service(username: str, password: str,
                          *, transport: httpx.BaseTransport | None = None
                          ) -> tuple[bool, str]:
    """登录 → 拉配置 → 校验 → 落盘 → 登出。返回 (成功与否, 中文结果)。

    transport 仅测试注入用（httpx.MockTransport，零联网）。
    """
    from bll.auth.service import load_auth_config

    cfg = load_auth_config()
    base = str(cfg.get("base_url") or "").strip().rstrip("/")
    if not base or base.startswith("TODO"):
        return False, "还没有配置账号服务地址（config/auth.yaml 的 base_url）。"
    username = (username or "").strip()
    if not username or not password:
        return False, "请把账号和密码都填上。"

    timeout = float(cfg.get("timeout_s") or 10)
    try:
        # trust_env=False：防 Windows 系统代理劫持（bll/auth/service.py 踩坑留档）
        with httpx.Client(trust_env=False, timeout=timeout,
                          transport=transport) as client:
            r = client.post(base + _LOGIN_PATH, json={
                "username": username, "password": password, "client": "desktop"})
            if r.status_code != 200:
                try:
                    detail = str(r.json().get("detail") or "")
                except ValueError:
                    detail = ""
                return False, detail or f"登录失败（服务器返回 {r.status_code}）。"
            token = str(r.json().get("token") or "")
            if not token:
                return False, "登录成功但服务器没有给出会话令牌，请联系管理员。"

            fr = client.get(base + _FETCH_PATH, headers={"X-Token": token})
            try:
                if fr.status_code == 404:
                    return False, ("服务器上还没有放模型配置文件，"
                                   "请联系管理员（/opt/erpf/private/llm.yaml）。")
                if fr.status_code != 200:
                    return False, f"取模型配置失败（服务器返回 {fr.status_code}）。"
                cfg_dict, why = validate_llm_yaml(fr.text)
                if cfg_dict is None:
                    return False, why
                target, backed = _install(fr.text)
            finally:
                try:
                    client.post(base + _LOGOUT_PATH, headers={"X-Token": token})
                except httpx.HTTPError:
                    pass          # 登出失败不影响结果，会话 30 天自然过期
    except httpx.HTTPError as exc:
        print(f"[llm_provision] 网络异常: {exc!r}", file=sys.stderr, flush=True)
        return False, "连不上公司服务器，请检查网络后重试。"
    except OSError as exc:
        print(f"[llm_provision] 落盘失败: {exc!r}", file=sys.stderr, flush=True)
        return False, "配置写不进本机数据盘，请检查磁盘后重试。"

    text_model = str((cfg_dict.get("text") or {}).get("model") or "未知")
    vision_model = str((cfg_dict.get("vision") or {}).get("model") or "未知")
    return True, (f"模型服务已连接：文本 {text_model}，视觉 {vision_model}。"
                  f"配置已存到本机数据盘{backed}，立即生效。")
