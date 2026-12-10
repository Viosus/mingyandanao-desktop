"""网页版服务端参数：代码层缺省 + `<data_root>/web/web.yaml` 浅覆盖（2026-10-26）。

铁律 4：限值不硬编码。模板 `web/config/web.example.yaml`（不在 `config/` 里：那个目录的模板随电脑版安装包发到每台工厂电脑，
网页版的参数与它们无关），代码层 `DEFAULTS` 逐项等于模板（`tests/test_web_server.py` 钉着）——升级上来的进程那份
web.yaml 只写了要改的几格，新加的键照样有值。数字一律夹在合理范围里，写坏了按缺省走，不抛。
"""

from __future__ import annotations

import copy
import math
from pathlib import Path

import yaml

DEFAULTS: dict = {
    "session": {"cookie_name": "brain_web", "idle_hours": 12, "absolute_days": 30, "secure_cookie": True},
    "auth": {"base_url": "", "timeout_s": 8, "refresh_minutes": 60,
             "login_window_s": 300, "login_max_attempts": 10},
    "jobs": {"heavy_workers": 2, "light_workers": 4, "keep_finished_minutes": 120, "heartbeat_s": 15},
    "uploads": {"max_mb": 200, "keep_hours": 24},
    "frontend": {"dist": ""},
    # 每天把服务器上按人存的那几样备份到本厂私有桶（web/server/backup.py，第 8 期）
    "backup": {"enabled": True, "keep_days": 14, "max_mb": 200},
    # AI 收件箱的后台核对（web/server/inbox.py，第 7 期）：关掉就一条线程都不起（测试缺省关，`testing.make_app`）
    "inbox": {"auto": True},
    # 本机的手机服务端调的那几条（web/server/routers/mobile_bridge.py，2026-11-08）：叫这一份收件箱读文件、排合同草稿
    "bridge": {"enabled": True},
}

#: 数字项的范围（下限, 上限）：越界夹回来，读不成数用缺省
_RANGES = {
    ("session", "idle_hours"): (1, 24 * 30),
    ("session", "absolute_days"): (1, 30),
    ("auth", "timeout_s"): (2, 60),
    ("auth", "refresh_minutes"): (5, 24 * 60),
    ("auth", "login_window_s"): (30, 3600),
    ("auth", "login_max_attempts"): (3, 100),
    ("jobs", "heavy_workers"): (1, 8),
    ("jobs", "light_workers"): (1, 16),
    ("jobs", "keep_finished_minutes"): (5, 24 * 60),
    ("jobs", "heartbeat_s"): (5, 60),
    ("uploads", "max_mb"): (1, 1024),
    ("uploads", "keep_hours"): (1, 24 * 30),
    ("backup", "keep_days"): (1, 365),
    ("backup", "max_mb"): (1, 2048),
}

#: 外观：字号四档（与电脑版设置页 `activity/settings_activity._FONT_SCALES` 一样，`tests/test_web_server.py` 钉着）
FONT_SCALES = (("小", 0.9), ("标准", 1.0), ("大", 1.15), ("特大", 1.3))
#: 外观：主题两种（`bll/widgets/theme.py` 的 LIGHT / DARK）
THEMES = (("浅色", "light"), ("深色", "dark"))

TEMPLATE = Path(__file__).resolve().parents[1] / "config" / "web.example.yaml"


def _num(value, default, lo, hi):
    if isinstance(value, bool):
        return default
    try:
        n = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(n):
        return default
    n = min(max(n, lo), hi)
    return int(n) if isinstance(default, int) else n


def _merge(base: dict, over) -> dict:
    out = copy.deepcopy(base)
    if not isinstance(over, dict):
        return out
    for section, values in over.items():
        if section in out and isinstance(values, dict):
            for key, value in values.items():
                if key in out[section]:
                    out[section][key] = value
    return out


def normalize(raw: dict) -> dict:
    """按缺省的类型与范围收一遍（写坏了的格按缺省走）。"""
    out = _merge(DEFAULTS, raw)
    for (section, key), (lo, hi) in _RANGES.items():
        out[section][key] = _num(out[section][key], DEFAULTS[section][key], lo, hi)
    out["session"]["secure_cookie"] = bool(out["session"]["secure_cookie"])
    out["backup"]["enabled"] = out["backup"]["enabled"] is not False
    out["inbox"]["auto"] = out["inbox"]["auto"] is not False
    out["bridge"]["enabled"] = out["bridge"]["enabled"] is not False
    for section, key in (("session", "cookie_name"), ("auth", "base_url"), ("frontend", "dist")):
        out[section][key] = str(out[section][key] or "").strip()
    if not out["session"]["cookie_name"]:
        out["session"]["cookie_name"] = DEFAULTS["session"]["cookie_name"]
    return out


def config_path() -> Path:
    from bll.config import data_path

    return Path(data_path("web", "web.yaml"))


def load() -> dict:
    """缺省 + `<data_root>/web/web.yaml`。文件不在或读坏了就是缺省。"""
    raw: dict = {}
    path = config_path()
    if path.is_file():
        try:
            got = yaml.safe_load(path.read_text(encoding="utf-8-sig"))
            raw = got if isinstance(got, dict) else {}
        except (OSError, yaml.YAMLError):
            raw = {}
    return normalize(raw)
