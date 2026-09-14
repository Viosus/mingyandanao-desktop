# -*- coding: utf-8 -*-
"""登录公司账号，自动拉取公司数据库（RDS MySQL）的连接配置（2026-09-05 共库拍板）。

拍板：ERPF 与「锦绣前程综合管理系统」共库，目标是阿里云 RDS MySQL，不把数据存在 ECS 上；
ERPF 用专用账号 `erpf_app`，口令**不进安装包、不进 git**——只放公司云服务器私有目录
`/opt/erpf/private/db.yaml`（nginx `auth_request` 经 glassauth 校验登录 token 后才放行），
装好的应用在设置页「登录并连接」时与模型配置一起取回本机数据盘 `<data_root>/config/db.yaml`。
换口令只改服务器那一份 + MySQL `ALTER USER`，各机重新登录一次就拿到新的。

通道复用 bll/auth/provision.py（与 llm.yaml 同一条路）；本模块只管**校验规则**与文案：

- `engine` 必须是 mysql；
- 主机必须命中**代码里写死**的白名单（阿里云 RDS 的地址后缀；过渡期加了若依现在的自建库 IP）——
  配置可改的白名单等于没有白名单（同 llm_provision._ALLOWED_HOSTS 的做法）；服务器被改也不会
  把订单数据发去别家的库；
- 账号不许是 root 一类的管理员账号（应用只该有 DML）；口令非空非占位；
- 表前缀必须形如 `erpf_`（小写字母开头、下划线结尾），防止前缀撞上若依的表。
成功文案只带主机 / 库 / 账号，**不含口令**；全程不打印任何口令。
"""

from __future__ import annotations

import re

import httpx
import yaml

#: 阿里云 RDS MySQL 的外网 / 内网地址都以这个后缀结尾
_ALLOWED_HOST_SUFFIXES = (".mysql.rds.aliyuncs.com",)
#: 过渡期：若依系统现在的自建库（迁到 RDS 后可删掉这一行）
_ALLOWED_HOSTS = ("112.124.69.234",)
_ROOT_LIKE = ("root", "admin", "administrator", "sa")
_PREFIX_RE = re.compile(r"^[a-z][a-z0-9_]*_$")

_FETCH_PATH = "/erpf-private/db.yaml"
TARGET_NAME = "db.yaml"


def host_allowed(host: str) -> bool:
    h = str(host or "").strip().lower()
    if not h:
        return False
    if h in _ALLOWED_HOSTS:
        return True
    return any(h.endswith(suffix) and len(h) > len(suffix) for suffix in _ALLOWED_HOST_SUFFIXES)


def validate_db_yaml(text: str) -> tuple[dict | None, str]:
    """校验服务器下发的数据库连接配置。不合规整份拒收，理由用中文说清。"""
    try:
        cfg = yaml.safe_load(text)
    except yaml.YAMLError:
        return None, "服务器下发的内容不是合法的配置格式，已拒收。"
    if not isinstance(cfg, dict):
        return None, "服务器下发的内容不是配置文件，已拒收。"
    if str(cfg.get("engine") or "").strip().lower() != "mysql":
        return None, "服务器下发的数据库配置不是 MySQL（engine 不对），已拒收。"
    host = str(cfg.get("host") or "").strip()
    if not host_allowed(host):
        return None, ("下发的数据库主机不在授权名单里（只允许阿里云 RDS 的地址），"
                      "整份配置已拒收——请联系管理员核对服务器上的配置。")
    user = str(cfg.get("user") or "").strip()
    if not user:
        return None, "下发的配置没写数据库账号，已拒收。"
    if user.lower() in _ROOT_LIKE or user.lower().startswith("root"):
        return None, f"下发的数据库账号「{user}」是管理员账号，ERPF 只能用专用账号，已拒收。"
    password = str(cfg.get("password") or "")
    if not password or password.startswith("TODO"):
        return None, "下发的配置里口令是空的或占位符，已拒收。"
    if not str(cfg.get("database") or "").strip():
        return None, "下发的配置没写库名，已拒收。"
    prefix = str(cfg.get("table_prefix") or "erpf_")
    if not _PREFIX_RE.match(prefix):
        return None, f"下发的表前缀「{prefix}」不合规（要像 erpf_ 这样：小写字母开头、下划线结尾），已拒收。"
    try:
        port = int(cfg.get("port") or 3306)
    except (TypeError, ValueError):
        return None, "下发的配置里端口不是数字，已拒收。"
    if not (1 <= port <= 65535):
        return None, "下发的配置里端口不对，已拒收。"
    return cfg, ""


def connect_company_database(username: str, password: str,
                             *, transport: httpx.BaseTransport | None = None
                             ) -> tuple[bool, str]:
    """登录 → 拉 db.yaml → 校验 → 落盘 → 登出。返回 (成功与否, 中文结果，不含口令)。

    **生产代码已经不走这条路了**（2026-09-13 登录合一）：设置页那颗「登录并连接」按钮是唯一的
    调用点，它并进「账号与权限」面板的「登录」之后，本函数只剩测试在调——那几条用例锁着
    `fetch_private_file` 这条通用通道的真实行为（备份、原子写、用完登出），所以留着。
    **新代码别用它**：它不验「下发的密钥能不能验过这个账号的令牌」、也不验公司对不对得上，
    那两道闸门只在 `provision.login_and_provision` / `refresh_provision` 里。要取配置走那两个。
    """
    from bll.auth.provision import fetch_private_file

    ok, said, cfg, backed = fetch_private_file(
        username, password, remote_path=_FETCH_PATH, target_name=TARGET_NAME,
        validator=validate_db_yaml, what="数据库连接配置",
        missing_hint="服务器上还没有放数据库连接配置，请联系管理员（/opt/erpf/private/db.yaml）。",
        transport=transport)
    if not ok:
        return False, said
    # 换了库就得重新核对一次表结构
    try:
        from bll.store import db as db_mod

        db_mod._VERIFIED.clear()  # noqa: SLF001 - 同包内部状态
    except Exception:  # noqa: BLE001
        pass
    return True, (f"公司数据库已连接：主机 {cfg.get('host')}，库 {cfg.get('database')}，"
                  f"账号 {cfg.get('user')}。配置已存到本机数据盘{backed}，下次读写即走公司数据库。")


def status_text() -> str:
    """设置页显示用：当前数据库引擎与主机（不含口令）。"""
    from bll.config import load_db_config

    cfg = load_db_config()
    if str(cfg.get("engine") or "sqlite") != "mysql":
        return "单机 SQLite（本机数据盘）。登录公司账号后自动切到公司数据库。"
    host = str(cfg.get("host") or "未提供")
    return f"公司数据库 MySQL：主机 {host}，库 {cfg.get('database') or '未提供'}，账号 {cfg.get('user') or '未提供'}"
