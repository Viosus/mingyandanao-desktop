"""车间草稿本的参数：`config/shop.yaml` 逐项盖在代码缺省上（铁律 4）。

为什么代码里要有一份同值的缺省：装机那天铺到数据盘的配置，之后覆盖安装原样保留；新版模板里新增的一整份 `shop.yaml`
在升级上来的机器上根本不存在——读不到就得退回这里（`tests/test_shop_config.py` 钉着模板与这里逐项相等）。
数字越界夹回去，写坏了（不是数、NaN、无穷大）按缺省。

纯 bll，只 import 标准库与 `bll.config`。
"""

from __future__ import annotations

import re

#: 代码层缺省，与 `config/shop.example.yaml` 逐项相等
DEFAULTS: dict = {
    "sync": {"minutes": 10, "recent_days": 30, "max_orders": 40},
    "render": {"sheet_dpi": 150, "drawing_dpi": 150, "max_px": 4096},
    "layout": {"row_min_h": 34, "check_col_min": 34, "check_col_max": 56, "font_pt": 10},
    "match": {"pdf_token_max_pages": 3, "project_days": 90, "project_max_orders": 10},
    "scan": {"workers": 4, "max_pages": 120, "retry_hours": 6, "edge": 2000},
    "marks": {"max_points": 500, "max_batch": 100, "max_bytes": 32768, "max_page_strokes": 1500,
              "fetch_limit": 1000, "poll_s": 4},
    "pages": {"cache_mb": 300},
    "layers": {
        "planner": "排单",
        "colors": ["#D4380D", "#D48806", "#389E0D", "#08979C", "#0958D9", "#531DAB",
                   "#C41D7F", "#AD6800", "#5B8C00", "#006D75", "#1D39C4", "#9E1068"],
        "planner_color": "#1F1F1F",
    },
}

#: (段, 键, 下限, 上限)：数字越界夹回去。段名与键名在这里各出现一次——模板里每一格都由这张表读到
_CLAMPS = (
    ("sync", "minutes", 0, 1440), ("sync", "recent_days", 1, 365), ("sync", "max_orders", 1, 500),
    ("render", "sheet_dpi", 72, 300), ("render", "drawing_dpi", 72, 300), ("render", "max_px", 1024, 8192),
    ("layout", "row_min_h", 20, 80), ("layout", "check_col_min", 20, 80), ("layout", "check_col_max", 24, 120),
    ("layout", "font_pt", 7, 16),
    ("match", "pdf_token_max_pages", 1, 50), ("match", "project_days", 0, 3650),
    ("match", "project_max_orders", 0, 50),
    ("scan", "workers", 0, 8), ("scan", "max_pages", 1, 500), ("scan", "retry_hours", 1, 720),
    ("scan", "edge", 800, 4096),
    ("marks", "max_points", 50, 2000), ("marks", "max_batch", 1, 500), ("marks", "max_bytes", 2048, 262144),
    ("marks", "max_page_strokes", 100, 20000), ("marks", "fetch_limit", 50, 5000), ("marks", "poll_s", 2, 120),
    ("pages", "cache_mb", 20, 20000),
)
_COLOR_RE = re.compile(r"#[0-9A-Fa-f]{6}\Z")
_LAYER_NAME_MAX = 12


def _color(value, default: str) -> str:
    text = str(value or "").strip()
    return text.upper() if _COLOR_RE.match(text) else default


def settings(cfg: dict | None = None) -> dict:
    """现在生效的那一份（每次现读：改完 shop.yaml 即生效）。`cfg` 给了就不读文件（测试用）。永不抛。"""
    if cfg is None:
        try:
            from bll.config import load_shop_config

            cfg = load_shop_config()
        except Exception:  # noqa: BLE001 - 配置读不出按缺省
            cfg = {}
    cfg = cfg if isinstance(cfg, dict) else {}
    out = {section: dict(values) for section, values in DEFAULTS.items()}
    out["layers"]["colors"] = list(DEFAULTS["layers"]["colors"])
    for section, key, lo, hi in _CLAMPS:
        got = cfg.get(section)
        raw = got.get(key) if isinstance(got, dict) else None
        if raw is None or isinstance(raw, bool):
            continue
        try:
            value = float(raw)
            if value != value or value in (float("inf"), float("-inf")):
                raise ValueError
            out[section][key] = int(min(max(value, lo), hi))
        except (TypeError, ValueError, OverflowError):
            out[section][key] = DEFAULTS[section][key]
    if out["layout"]["check_col_max"] < out["layout"]["check_col_min"]:
        out["layout"]["check_col_max"] = out["layout"]["check_col_min"]
    layers = cfg.get("layers")
    if isinstance(layers, dict):
        name = str(layers.get("planner") or "").strip()
        if name and len(name) <= _LAYER_NAME_MAX:
            out["layers"]["planner"] = name
        colors = layers.get("colors")
        if isinstance(colors, (list, tuple)):
            good = [_color(c, "") for c in colors]
            good = [c for c in good if c]
            if good:
                out["layers"]["colors"] = good
        out["layers"]["planner_color"] = _color(layers.get("planner_color"), DEFAULTS["layers"]["planner_color"])
    return out


def planner_layer(conf: dict | None = None) -> str:
    """排单的人自己那一层的名字。"""
    return str((conf or settings())["layers"]["planner"])


def flow_colors(flow, conf: dict | None = None) -> list:
    """这张任务单各道工序图层的颜色：照工艺流程的先后一道一个，不够用从头再轮；最后一项是「排单」那一层。
    交回 `[{"name": 工序, "color": "#RRGGBB"}]`，写进清单——三端画出来同一个颜色。"""
    conf = conf or settings()
    palette = conf["layers"]["colors"] or DEFAULTS["layers"]["colors"]
    out = [{"name": str(step), "color": palette[i % len(palette)]} for i, step in enumerate(flow or ())]
    out.append({"name": planner_layer(conf), "color": conf["layers"]["planner_color"]})
    return out
