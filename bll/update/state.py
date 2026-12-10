"""自动更新记在 ui.yaml `update:` 段里的几格（2026-10-11，程序写）。

- `last_check`：上次去看版本是什么时候（北京时间 `bll.clock.now_str()` 的写法）；
- `snoozed_version` / `snoozed_at`：人点过「稍后」的那个版本号与点的时间——`snooze_hours`（app.yaml，缺省 12）之内
  这一版不再弹窗问；过了时间、出了更新的版本都再问；
- `latest_seen`：上次看到服务器上是哪一版（设置页「关于」的「最新版本」那一行是数据，照它写）。

**2026-11-26 起「稍后」不再是永远跳过这一版**（用户：「很多用户反映自动更新的提示不明显，或者根本就没有自动更新」）。
服务器日志实查：一台 1.20.3 的电脑 11-24 10:52 取到了 1.21.0 的版本信息、没下载，第二天人去下载页手动装的——原先
「稍后」= 这一版永远不再问，标题栏上也没有任何一处还摆着它。没有 `snoozed_at` 的老记录（2026-11-26 之前点的「稍后」）
不算数：那几台下一次启动照问。

写走 `update_ui_config(update=…)`（一层浅合并，整段给）；代码缺省 `UPDATE_STATE_DEFAULT` 与 `config/ui.example.yaml`
逐格相等（用例钉着），老机器那份 ui.yaml 读不到这一段照缺省。
"""

from __future__ import annotations

import datetime as _dt

#: 与 `config/ui.example.yaml` 的 `update:` 段逐格相等
UPDATE_STATE_DEFAULT: dict = {"last_check": "", "snoozed_version": "", "snoozed_at": "", "latest_seen": ""}
#: 没给小时数时「稍后」管多久（与 `bll/update/config.UPDATE_DEFAULTS["snooze_hours"]` 同值）
SNOOZE_HOURS = 12
_FMT = "%Y-%m-%d %H:%M:%S"


def read(cfg: dict | None = None) -> dict:
    """现在记着的几格（都是字符串；写坏了当空）。"""
    if cfg is None:
        try:
            from bll.config import load_ui_config

            cfg = load_ui_config()
        except Exception:  # noqa: BLE001
            cfg = {}
    section = cfg.get("update") if isinstance(cfg, dict) else None
    out = dict(UPDATE_STATE_DEFAULT)
    if isinstance(section, dict):
        for key in out:
            out[key] = _text(section.get(key))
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


def _parse(raw: str):
    try:
        return _dt.datetime.strptime(str(raw or "")[:19], _FMT)
    except ValueError:
        return None


def _now():
    from bll import clock

    return clock.now()


def mark_checked(now_str: str, latest_seen: str | None = None) -> bool:
    """查过一次：记时间；看到了哪一版就一并记（没看到的照旧留着上一次的）。"""
    if latest_seen is None:
        return _write(last_check=now_str)
    return _write(last_check=now_str, latest_seen=latest_seen)


def snooze(version: str, now_str: str | None = None) -> bool:
    """人点了「稍后」：记这一版与点的时间。"""
    if now_str is None:
        from bll import clock

        now_str = clock.now_str()
    return _write(snoozed_version=version, snoozed_at=now_str)


def is_snoozed(version: str, cfg: dict | None = None, *, now: _dt.datetime | None = None,
               hours: int | None = None) -> bool:
    """这一版是不是点过「稍后」、还没过 `hours` 小时。时间读不出（含 2026-11-26 之前只记了版本号的老记录）不算。"""
    want = str(version or "").strip()
    record = read(cfg)
    if not want or record.get("snoozed_version") != want:
        return False
    at = _parse(record.get("snoozed_at") or "")
    if at is None:
        return False
    try:
        span = _dt.timedelta(hours=max(1, int(hours if hours is not None else SNOOZE_HOURS)))
    except (TypeError, ValueError, OverflowError):
        span = _dt.timedelta(hours=SNOOZE_HOURS)
    current = (now if now is not None else _now()).replace(tzinfo=None)
    return _dt.timedelta(0) <= current - at < span


def due(now: _dt.datetime, hours: int, cfg: dict | None = None) -> bool:
    """到没到该再查一次的点：没查过、记的时间读不出、或距上次超过 `hours` 小时。"""
    last = _parse(read(cfg).get("last_check") or "")
    if last is None:
        return True
    try:
        span = _dt.timedelta(hours=max(1, int(hours)))
    except (TypeError, ValueError, OverflowError):
        span = _dt.timedelta(hours=24)
    return (now.replace(tzinfo=None) - last) >= span
