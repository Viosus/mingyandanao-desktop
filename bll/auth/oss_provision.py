# -*- coding: utf-8 -*-
"""登录公司账号，自动拉取云存储（阿里云 OSS）的连接配置（2026-09-06 所有文件上云的收尾）。

背景：db.yaml / llm.yaml 早已走「登录公司账号 → 从公司云服务器私有目录取回 → 校验 → 落本机数据盘」
这条路（bll/auth/provision.py 通用通道）。oss.yaml 起初是管理员每台机手工填，2026-09-06 用户拍板
「加上 oss.yaml 自动下发」，于是照 db_provision 的样子补上这一份：服务器只放一份
`/opt/erpf/private/oss.yaml`（nginx `auth_request` 经 glassauth 校验登录 token 后才放行），
客户端在设置页「登录并连接」时与 llm.yaml / db.yaml 一起取回到 `<data_root>/config/oss.yaml`。
换密钥只改服务器那一份，各机重新登录一次就拿到新的。

本模块只管**校验规则**与文案；校验复用 bll/store/oss.OssConfig.is_ready：

- endpoint 必须命中**代码里写死**的阿里云 OSS 地域域名（`oss-<地域>.aliyuncs.com`）——配置可改的白名单
  等于没有白名单；服务器被改也不会把料单和聊天截图传去别家的桶；
- 桶名、AccessKey ID / Secret 非空非占位；`enabled: false` 的配置视为不像正式配置，整份拒收；
- 键前缀只允许小写字母、数字、`/`、`_`、`-`，防止注入奇怪路径。
成功文案只带桶名与 endpoint，**不含任何密钥**；全程不打印密钥。
"""

from __future__ import annotations

import re

import httpx
import yaml

_FETCH_PATH = "/erpf-private/oss.yaml"
TARGET_NAME = "oss.yaml"
_PREFIX_RE = re.compile(r"^[a-z0-9_\-/]*$")


def validate_oss_yaml(text: str) -> tuple[dict | None, str]:
    """校验服务器下发的云存储配置。不合规整份拒收，理由用中文说清。"""
    from bll.store.oss import OssConfig

    try:
        cfg = yaml.safe_load(text)
    except yaml.YAMLError:
        return None, "服务器下发的内容不是合法的配置格式，已拒收。"
    if not isinstance(cfg, dict):
        return None, "服务器下发的内容不是配置文件，已拒收。"
    parsed = OssConfig.from_dict(cfg)
    if not parsed.enabled:
        return None, "服务器下发的云存储配置是关闭状态（enabled: false），不像正式配置，已拒收。"
    ok, why = parsed.is_ready()
    if not ok:
        # is_ready 的文案是给本机看的；这里换成「下发被拒」的口吻，并点明去找管理员
        if "endpoint" in why:
            return None, ("下发的云存储 endpoint 不在授权名单里（只允许阿里云 OSS 的地域域名），"
                          "整份配置已拒收——请联系管理员核对服务器上的配置。")
        return None, f"下发的云存储配置不完整：{why} 已拒收。"
    if not _PREFIX_RE.match(parsed.key_prefix):
        return None, f"下发的对象键前缀「{parsed.key_prefix}」含不允许的字符，已拒收。"
    return cfg, ""


def connect_object_storage(username: str, password: str,
                           *, transport: httpx.BaseTransport | None = None
                           ) -> tuple[bool, str]:
    """登录 → 拉 oss.yaml → 校验 → 落盘 → 登出。返回 (成功与否, 中文结果，不含密钥)。

    **生产代码已经不走这条路了**（2026-09-13 登录合一）：设置页那颗「登录并连接」按钮是唯一的
    调用点，它并进「账号与权限」面板的「登录」之后，本函数只剩测试在调——那几条用例锁着
    `fetch_private_file` 这条通用通道的真实行为（备份、原子写、用完登出），所以留着。
    **新代码别用它**：它不验「下发的密钥能不能验过这个账号的令牌」、也不验公司对不对得上，
    那两道闸门只在 `provision.login_and_provision` / `refresh_provision` 里。要取配置走那两个。
    """
    from bll.auth.provision import fetch_private_file
    from bll.store.oss import OssConfig

    ok, said, cfg, backed = fetch_private_file(
        username, password, remote_path=_FETCH_PATH, target_name=TARGET_NAME,
        validator=validate_oss_yaml, what="云存储配置",
        missing_hint="服务器上还没有放云存储配置，请联系管理员（/opt/erpf/private/oss.yaml）。",
        transport=transport)
    if not ok:
        return False, said
    parsed = OssConfig.from_dict(cfg)
    return True, (f"云存储已连接：桶 {parsed.bucket}，endpoint {parsed.endpoint}。"
                  f"配置已存到本机数据盘{backed}，之后导入的文件会自动上云。")


def status_text() -> str:
    """设置页显示用（不含密钥）。"""
    from bll.store.oss import status_text as _oss_status

    return _oss_status()
