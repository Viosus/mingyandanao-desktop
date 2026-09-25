"""维护模式口令：pbkdf2 哈希的生成与校验（用户反馈第 13 条的「高权限对话」）。

口径（2026-08-28 拍板：新建会话时选「维护模式」+ 口令,不依赖账号系统）：

- 口令哈希存 `config/auth.yaml` 的 `maintenance.passphrase_hash`。
  **程序永远不写那份文件**（`bll/config.py` 的 `_WRITABLE` 白名单只有 ui 和 paths）,
  由 `tools/maintenance_passphrase.py` 打印哈希,人手工粘贴。
- **没配置口令 = 不能开维护会话**,绝不默认放行——「没设密码所以随便进」
  在权限系统里是最经典的洞。
- 校验用 `secrets.compare_digest` 防时序侧信道（照 `bll/auth/tokens.py` 的惯例）。

**如实交代边界**：这道口令防的是「误改」不是「恶意改」。哈希就在本机配置文件里,
有权改配置的人把它换成自己的哈希就进来了。真要分权,得启用公司账号系统
（`bll/auth/service.py`）,这里不假装做到了做不到的事。

读配置走 `bll.auth.service.load_auth_config`——auth.yaml 的读取口径全项目只能有
一份。2026-09-12 起那份是「安装目录为底、数据盘 `<data_root>/config/auth.yaml` 浅覆盖」，
但 **`maintenance` 段只认安装目录那份**（`service._LOCAL_ONLY_KEYS`）：下发能覆盖它 =
服务器能替换本机的维护口令。所以这里读到的哈希永远来自安装目录，与本段第一条一致。
注：import 本模块会触发 `bll/auth/__init__` 把 service 连带 httpx 一起装载;
httpx 本来就是硬依赖（llm_client 用),不构成额外负担,但别在这里追求「零依赖」。
"""

from __future__ import annotations

import hashlib
import secrets

from bll.auth.service import load_auth_config

#: pbkdf2 迭代次数。2026 年的桌面机上约几十毫秒——口令一次输入用一整个会话,
#: 这点延迟换穷举成本是值得的。改这个数不影响已有哈希（哈希串里自带迭代数）。
_ITERATIONS = 300_000

_PREFIX = "pbkdf2_sha256"


def make_hash(passphrase: str) -> str:
    """生成可存进 auth.yaml 的哈希串：pbkdf2_sha256$迭代数$盐hex$哈希hex。"""
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", passphrase.encode("utf-8"),
                                 salt, _ITERATIONS)
    return f"{_PREFIX}${_ITERATIONS}${salt.hex()}${digest.hex()}"


def _stored_hash() -> str:
    try:
        cfg = load_auth_config() or {}
    except Exception:  # noqa: BLE001 - 配置读不了按未配置处理（不放行）
        return ""
    section = cfg.get("maintenance") or {}
    return str(section.get("passphrase_hash") or "").strip()


def is_configured() -> bool:
    """有没有配置维护口令。没配置 = 维护模式不可用（绝不默认放行）。"""
    return bool(_stored_hash())


def verify_passphrase(passphrase: str) -> tuple[bool, str]:
    """校验口令。返回 (是否通过, 中文人话)。

    口令原文**不进日志、不回显、不存任何地方**——本函数算完即弃。
    """
    stored = _stored_hash()
    if not stored:
        return False, ("还没有配置维护口令。请让管理员在这台机器上跑一次 "
                       "tools/maintenance_passphrase.py,按它的提示把哈希"
                       "写进 config/auth.yaml,再来开维护对话。")
    parts = stored.split("$")
    if len(parts) != 4 or parts[0] != _PREFIX:
        return False, ("config/auth.yaml 里的维护口令哈希格式不对——"
                       "请重新跑一次 tools/maintenance_passphrase.py 生成。")
    try:
        iterations = int(parts[1])
        salt = bytes.fromhex(parts[2])
        want = bytes.fromhex(parts[3])
    except ValueError:
        return False, ("config/auth.yaml 里的维护口令哈希读不出来——"
                       "请重新跑一次 tools/maintenance_passphrase.py 生成。")
    got = hashlib.pbkdf2_hmac("sha256", (passphrase or "").encode("utf-8"),
                              salt, iterations)
    if not secrets.compare_digest(got, want):
        return False, "口令不对。"
    return True, ""
