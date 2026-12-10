"""自动更新的几个旋钮：`app.yaml` 的 `update:` 段（2026-10-11，铁律 4）。

读法 = 代码缺省 ⊕ 随包模板 `app.example.yaml` 的 `update` 段 ⊕ 装机那份 `app.yaml` 的 `update` 段（同
`bll/inbox/config._layered` 的道理）：装机那天铺到安装目录的 app.yaml 之后覆盖安装原样保留，老机器那份没有这一段，
只读它就永远读不到；拿模板垫底、再让人手改过的盖上去。数值夹逼、写坏退回缺省。

2026-11-26（用户：「很多用户反映自动更新的提示不明显，或者根本就没有自动更新」）：`check_hours` 缺省 24 → 6，
多一格 `snooze_hours`（「稍后」之后这一版多久不再弹窗问，缺省 12）。**装机那份里的 `check_hours: 24` 当没写**
（`LEGACY_CHECK_HOURS`）：10-11 之后装的机器那份 app.yaml 是整份抄的模板，24 是抄下来的老缺省、不是人选的——
不认它，模板改成 6 在那些机器上永远不生效（同 `bll.config.is_legacy_eye_offset` 那条口径）。
"""

from __future__ import annotations

#: 代码层缺省（与 `config/app.example.yaml` 的 `update:` 段逐格相等，用例钉着）
UPDATE_DEFAULTS: dict = {"enabled": True, "check_hours": 6, "snooze_hours": 12, "timeout_s": 20}
_LIMITS = {"check_hours": (1, 720), "snooze_hours": (1, 720), "timeout_s": (3, 120)}
#: 2026-11-26 之前模板里的 check_hours：装机那份里写着它当没写（见文件头）
LEGACY_CHECK_HOURS = 24


def _bool(value, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        low = value.strip().lower()
        if low in ("true", "yes", "on", "1", "是"):
            return True
        if low in ("false", "no", "off", "0", "否"):
            return False
        return default
    if isinstance(value, (int, float)):
        return bool(value)
    return default


def _int(value, default: int, low: int, high: int) -> int:
    try:
        got = int(float(value))
    except (TypeError, ValueError, OverflowError):
        return default
    return min(high, max(low, got))


def settings(cfg: dict | None = None) -> dict:
    """现在生效的 `update` 段。`cfg` 给了就当装机那份（测试用）。"""
    out = dict(UPDATE_DEFAULTS)
    layers = []
    try:
        from bll.config import load_app_config, load_template_yaml

        layers.append((load_template_yaml("app").get("update"), False))
        real = cfg if cfg is not None else load_app_config()
        layers.append(((real or {}).get("update"), True))
    except Exception:  # noqa: BLE001 - 配置读不出照缺省
        if cfg is not None:
            layers.append(((cfg or {}).get("update"), True))
    for layer, installed in layers:
        if not isinstance(layer, dict):
            continue
        for key in out:
            if key not in layer:
                continue
            if installed and key == "check_hours" and _is_legacy_hours(layer[key]):
                continue                    # 装机那天抄下来的老缺省，不是人选的
            out[key] = layer[key]
    out["enabled"] = _bool(out.get("enabled"), UPDATE_DEFAULTS["enabled"])
    out["check_hours"] = _int(out.get("check_hours"), UPDATE_DEFAULTS["check_hours"], *_LIMITS["check_hours"])
    out["snooze_hours"] = _int(out.get("snooze_hours"), UPDATE_DEFAULTS["snooze_hours"], *_LIMITS["snooze_hours"])
    out["timeout_s"] = _int(out.get("timeout_s"), UPDATE_DEFAULTS["timeout_s"], *_LIMITS["timeout_s"])
    return out


def _is_legacy_hours(value) -> bool:
    try:
        return float(value) == LEGACY_CHECK_HOURS
    except (TypeError, ValueError, OverflowError):
        return False
