"""自动更新记在 ui.yaml `update:` 段里的几格（2026-10-11，程序写）。

- `last_check`：上次去看版本是什么时候（北京时间 `bll.clock.now_str()` 的写法）；
- `snoozed_version`：人点过「稍后」的那个版本号——那一版不再问，出了更新的版本再问；
- `latest_seen`：上次看到服务器上是哪一版（设置页「关于」的「最新版本」那一行是数据，照它写）。

写走 `update_ui_config(update=…)`（一层浅合并，整段给）；代码缺省 `UPDATE_STATE_DEFAULT` 与 `config/ui.example.yaml`
逐格相等（用例钉着），老机器那份 ui.yaml 读不到这一段照缺省。
"""

from __future__ import annotations

import datetime as _dt

#: 与 `config/ui.example.yaml` 的 `update:` 段逐格相等
UPDATE_STATE_DEFAULT: dict = {"last_check": "", "snoozed_version": "", "latest_seen": ""}
_FMT = "%Y-%m-%d %H:%M:%S"


def read(cfg: dict | None = None) -> dict:
    """现在记着的三格（都是字符串；写坏了当空）。"""
    if cfg is None:
        try:
            from bll.config import load_ui_config

            cfg = load_ui_config()
        except Exception:  # noqa: BLE001
            cfg = {}
    section = cfg.get("update") if isinstance(cfg, dict) else None
    out = dict(UPDATE_STATE_DEFAULT)
    if isinstance(section, dict):
        out["last_check"] = _text(section.get("last_check"))
        out["snoozed_version"] = _text(section.get("snoozed_version"))
        out["latest_seen"] = _text(section.get("latest_seen"))
    return out


def _text(val) -> str:
    return str(val).strip() if isinstance(val, (str, int, float)) and not isinstance(val, bool) else ""


def _write(**fields) -> bool:
    try:
        from bll.config import update_ui_config

        current = read()
        current.update({k: str(v or "") for k, v in fields.items()})
        update_ui_config(update=current)
        return True
    except Exception:  # noqa: BLE001 - 记不下只是下次早一点再查一次，不拦任何事
        return False


def mark_checked(now_str: str, latest_seen: str | None = None) -> bool:
    """查过一次：记时间；看到了哪一版就一并记（没看到的照旧留着上一次的）。"""
    if latest_seen is None:
        return _write(last_check=now_str)
    return _write(last_check=now_str, latest_seen=latest_seen)


def snooze(version: str) -> bool:
    return _write(snoozed_version=version)


def is_snoozed(version: str, cfg: dict | None = None) -> bool:
    want = str(version or "").strip()
    return bool(want) and read(cfg).get("snoozed_version") == want


def due(now: _dt.datetime, hours: int, cfg: dict | None = None) -> bool:
    """到没到该再查一次的点：没查过、记的时间读不出、或距上次超过 `hours` 小时。"""
    raw = read(cfg).get("last_check") or ""
    try:
        last = _dt.datetime.strptime(raw[:19], _FMT)
    except ValueError:
        return True
    try:
        span = _dt.timedelta(hours=max(1, int(hours)))
    except (TypeError, ValueError, OverflowError):
        span = _dt.timedelta(hours=24)
    return (now.replace(tzinfo=None) - last) >= span
