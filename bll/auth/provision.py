# -*- coding: utf-8 -*-
"""登录公司账号 → 从服务器私有目录取一份受控配置 → 整份校验 → 备份 → 原子落盘 → 登出（通用通道）。

来历
----
2026-08-31 为模型密钥（llm.yaml）建的通道（见 bll/auth/llm_provision.py 文件头的拍板原话）；
2026-09-05 共库后，公司数据库的连接配置（db.yaml）也要走同一条路——于是把「登录 / 取 / 校验 /
落盘 / 登出」抽到这里，两份配置各自只写校验规则与文案。**行为与 llm 那条路逐字节一致**
（tests/test_llm_provision.py 锁着落盘字节与登出调用）。

口径
----
- 服务器侧：`/erpf-private/<文件>` 由 nginx `auth_request` 经 glassauth 校验登录 token（X-Token）。
- 客户端：httpx 一律 `trust_env=False`（防 Windows 系统代理劫持，bll/auth/service.py 踩坑留档）；
  `transport` 参数只给测试注入 MockTransport。
- **整份拒收**：校验器（validator）返回 (对象, 中文原因)，对象为 None 就一个字不落盘。
- 落盘 `<data_root>/config/<文件>`：先备份旧文件为 `<文件>.<时间戳>.bak`，再 `newline=""` 原子写
  （服务器给什么字节落什么字节；Windows 的换行翻译会把 CRLF 写成 CRCRLF，2026-08-31 真机抓到）。
- 这条通道在 `bll/config._WRITABLE` 白名单之外：只有设置页那颗按钮（人工输入账号密码）能走到，
  AI 工具够不着；全程不打印、不记录任何密钥内容。
"""

from __future__ import annotations

import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Callable

import httpx

_LOGIN_PATH = "/api/auth/login"
_LOGOUT_PATH = "/api/auth/logout"

#: 校验器：原文 → (解析后的对象 | None, 中文原因)
# 写成字符串(前向引用):**类型别名是普通赋值,`from __future__ import annotations`
# 管不到它**,`object | None` 会在导入时就求值,Python 3.9 以前直接 TypeError。
# Win7 版跑在 3.8 上,2026-09-09 打包时撞到。类型检查器照样读得懂字符串形式。
Validator = Callable[[str], "tuple[object | None, str]"]


def install_private_file(raw_text: str, target_name: str) -> tuple[Path, str]:
    """落到 <data_root>/config/<target_name>（查找顺序里的最高优先级）。先备份后原子写。"""
    from bll.config import user_config_dir

    target = user_config_dir() / target_name
    target.parent.mkdir(parents=True, exist_ok=True)
    backed = ""
    if target.is_file():
        bak = target.with_name(f"{target_name}.{datetime.now():%Y%m%d-%H%M%S}.bak")
        bak.write_bytes(target.read_bytes())
        backed = f"（原配置已备份为 {bak.name}）"
    tmp = target.with_name(target.name + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        f.write(raw_text)
    os.replace(tmp, target)
    try:
        os.chmod(target, 0o600)
    except OSError:
        pass
    return target, backed


def fetch_private_file(username: str, password: str, *, remote_path: str, target_name: str,
                       validator: Validator, what: str, missing_hint: str,
                       transport: httpx.BaseTransport | None = None,
                       ) -> tuple[bool, str, object | None, str]:
    """登录 → GET remote_path → 校验 → 落盘 → 登出。

    返回 (成功与否, 中文说明, 校验器给的对象, 备份说明)。失败时对象为 None、说明是可直接进
    界面的中文；成功时说明为空串（调用方按自己的语义拼成功文案）。
    """
    from bll.auth.service import load_auth_config

    cfg = load_auth_config()
    base = str(cfg.get("base_url") or "").strip().rstrip("/")
    if not base or base.startswith("TODO"):
        return False, "还没有配置账号服务地址（config/auth.yaml 的 base_url）。", None, ""
    username = (username or "").strip()
    if not username or not password:
        return False, "请把账号和密码都填上。", None, ""

    timeout = float(cfg.get("timeout_s") or 10)
    tag = target_name.split(".")[0]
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
                return False, detail or f"登录失败（服务器返回 {r.status_code}）。", None, ""
            token = str(r.json().get("token") or "")
            if not token:
                return False, "登录成功但服务器没有给出会话令牌，请联系管理员。", None, ""

            fr = client.get(base + remote_path, headers={"X-Token": token})
            try:
                if fr.status_code == 404:
                    return False, missing_hint, None, ""
                if fr.status_code != 200:
                    return False, f"取{what}失败（服务器返回 {fr.status_code}）。", None, ""
                payload, why = validator(fr.text)
                if payload is None:
                    return False, why, None, ""
                _target, backed = install_private_file(fr.text, target_name)
            finally:
                try:
                    client.post(base + _LOGOUT_PATH, headers={"X-Token": token})
                except httpx.HTTPError:
                    pass          # 登出失败不影响结果，会话 30 天自然过期
    except httpx.HTTPError as exc:
        print(f"[{tag}_provision] 网络异常: {exc!r}", file=sys.stderr, flush=True)
        return False, "连不上公司服务器，请检查网络后重试。", None, ""
    except OSError as exc:
        print(f"[{tag}_provision] 落盘失败: {exc!r}", file=sys.stderr, flush=True)
        return False, "配置写不进本机数据盘，请检查磁盘后重试。", None, ""
    return True, "", payload, backed
