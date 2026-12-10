"""审单：世界上没有的玻璃规格（2026-11-17）。

用户原话：「对于 21mm、22mm 等世界上不存在的玻璃制作要求并没有识别到。审单审查的不仅是工厂能不能做，还有『世界上
是否存在这样的玻璃』这种问题。」追问之后拍板（2026-11-17）：

- **单片玻璃的公称厚度按国标 GB 11614《平板玻璃》**：2、3、4、5、6、8、10、12、15、19、22、25mm——22 与 25 算存在
  （锦绣前程知识库「设备与加工能力」也写着原片常用 22、25）；21、7、9、11、14、16、18、20 这类一律算不存在。
- **PVB 胶片只有 0.38 的整数倍**（0.38、0.76、1.14、1.52、2.28、3.04……）；写成 1.0、0.5 的算不存在。
- **中空层按 6～30mm**（这一条没有国标硬数，用户「先按 6～30」）。

和工艺审核（`process_review`，「工厂能不能做」）是两件事：那边看这家厂的设备与工艺清单（21mm「不在工厂常用厚度里」只判
「要确认」，而且只看带尺寸的行），这边看的是**这种玻璃世上有没有**——有产品名就判，不要尺寸、不看哪家厂、零模型。
判出来的要向客户确认（卡片标红、进追问清单），不替人改成相近的规格（铁律 3）。

读法
----
- 每一种产品（`bll/inbox/products`，同一份来源里名字一样的算一种）用 `glass_spec.read` 拆层，读不出的不判。
- **只有一片、又写着夹胶 / 夹层 / 中空的不判**：「21.52mm 夹胶玻璃」写的是总厚，拆不出每一片。
- **几片中间那一片比最薄的玻璃还薄的当胶片**（「8+1.52+8」没写 PVB，`parse_layers` 读成一片 1.52mm 的玻璃）：
  认不出是 PVB 还是 SGP，不判。
- **数字后面紧跟「×」「*」的是尺寸不是厚度**（「45*45」），不判。
- 只判 PVB；SGP、EVA 没拍板，不判。

参数在 `config/inbox.yaml` 的 `glass_exists` 段（铁律 4），代码层 `DEFAULTS` 同值（`bll/inbox/config.INBOX_DEFAULTS` 也是它）。
纯 bll、零 Qt、零模型。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from bll.inbox import glass_spec
from bll.inbox.products import _TIMES

DEFAULTS: dict = {
    "enabled": True,
    # GB 11614《平板玻璃》的公称厚度（毫米）
    "pane_mm": [2, 3, 4, 5, 6, 8, 10, 12, 15, 19, 22, 25],
    "pane_source": "GB 11614《平板玻璃》",
    # PVB 只有这个数的整数倍
    "pvb_step_mm": 0.38,
    # 中空层（空气层 / 充气层）多厚算有
    "spacer_min_mm": 6,
    "spacer_max_mm": 30,
    # 写法上差这么一点照算对上（「1.5PVB」= 1.52，「0.8」= 0.76，「3.0」= 3.04）
    "tolerance_mm": 0.05,
}

#: 「只有一片、写着这些字」的是总厚度（「21.52mm 夹胶玻璃」），不判
_TOTAL_WORDS_RE = re.compile(r"夹胶|夹层|中空|双玻|三玻|夹丝|防火")
#: 数字后面紧跟乘号：尺寸，不是厚度（乘号的几种写法用 `products._TIMES` 那一份）
_SIZE_AFTER_RE = re.compile(r"^\s*\d+(?:\.\d+)?\s*(?:mm)?\s*" + _TIMES)


@dataclass(frozen=True)
class Finding:
    """一种产品里世上没有的那几层。"""

    config: str                      # 产品名 / 玻璃配置（原文）
    layers: tuple = ()               # 「21mm 的单片玻璃」「PVB 1.0mm」「中空层 35mm」
    why: tuple = ()                  # 每一层为什么算没有（数据：标准里有哪几种）
    source: str = ""
    file_id: int | None = None
    quote: str = ""
    lines: int = 0                   # 逐片的行数（价档与只有产品名的不算）

    @property
    def layer_text(self) -> str:
        return "；".join(self.layers)


@dataclass
class Settings:
    enabled: bool = True
    pane_mm: tuple = ()
    pane_source: str = ""
    pvb_step: float = 0.38
    spacer_min: float = 6.0
    spacer_max: float = 30.0
    tol: float = 0.05


def _num(value, default: float) -> float:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return default
    return v if v == v and v not in (float("inf"), float("-inf")) else default


def settings_of(settings: dict | None) -> Settings:
    """`inbox.yaml` 的 `glass_exists` 段盖在缺省上；写坏的格子照缺省（不让一格写坏把整个判断关掉）。"""
    raw = dict(DEFAULTS)
    got = (settings or {}).get("glass_exists") if isinstance(settings, dict) else None
    if isinstance(got, dict):
        raw.update({k: v for k, v in got.items() if v is not None})
    panes = []
    for t in raw.get("pane_mm") or []:
        v = _num(t, -1.0)
        if v > 0:
            panes.append(v)
    if not panes:
        panes = [float(t) for t in DEFAULTS["pane_mm"]]
    step = _num(raw.get("pvb_step_mm"), DEFAULTS["pvb_step_mm"])
    lo = _num(raw.get("spacer_min_mm"), DEFAULTS["spacer_min_mm"])
    hi = _num(raw.get("spacer_max_mm"), DEFAULTS["spacer_max_mm"])
    tol = _num(raw.get("tolerance_mm"), DEFAULTS["tolerance_mm"])
    return Settings(enabled=raw.get("enabled") is not False, pane_mm=tuple(sorted(set(panes))),
                    pane_source=str(raw.get("pane_source") or ""), pvb_step=step if step > 0 else 0.38,
                    spacer_min=lo, spacer_max=hi, tol=max(0.0, tol))


def enabled(settings: dict | None) -> bool:
    return settings_of(settings).enabled


def _mm(value: float) -> str:
    return glass_spec.fmt_mm(round(float(value), 3))


def _list_mm(values) -> str:
    return "、".join(_mm(v) for v in values)


def _pane_ok(t: float, cfg: Settings) -> bool:
    return any(abs(t - s) <= cfg.tol for s in cfg.pane_mm)


def _pvb_ok(t: float, cfg: Settings) -> bool:
    n = round(t / cfg.pvb_step)
    return n >= 1 and abs(t - n * cfg.pvb_step) <= cfg.tol


def check_config(config: str, settings: dict | Settings | None = None) -> tuple[tuple, tuple]:
    """一条配置里世上没有的那几层：((「21mm 的单片玻璃」…), (为什么…))。读不出、判不了的回两个空元组。"""
    cfg = settings if isinstance(settings, Settings) else settings_of(settings)
    spec = glass_spec.read(config)
    if spec.unreadable or not spec.panes:
        return (), ()
    text = spec.config
    if len(spec.panes) == 1 and not spec.films and not spec.spacers and _TOTAL_WORDS_RE.search(text):
        return (), ()                                  # 写的是总厚度，拆不出每一片
    layers: list = []
    why: list = []
    thinnest = min(cfg.pane_mm)
    many = len(spec.panes) > 1
    for i, p in enumerate(spec.panes):
        t = float(p.thickness_mm or 0)
        if t <= 0 or _SIZE_AFTER_RE.match(p.raw or ""):
            continue
        if many and 0 < i < len(spec.panes) - 1 and t < thinnest:
            continue                                   # 夹在中间、比最薄的玻璃还薄：没写名字的胶片（头尾那一片照样判）
        if not _pane_ok(t, cfg):
            name = f"{_mm(t)}mm 的单片玻璃"
            if name not in layers:
                layers.append(name)
                src = f"（{cfg.pane_source}）" if cfg.pane_source else ""
                why.append(f"单片玻璃的公称厚度只有 {_list_mm(cfg.pane_mm)}mm{src}")
    for f in spec.films:
        if str(f.kind or "").upper() != "PVB":
            continue
        t = float(f.thickness_mm or 0)
        if t <= 0:
            continue
        if not _pvb_ok(t, cfg):
            name = f"PVB {_mm(t)}mm"
            if name not in layers:
                layers.append(name)
                why.append(f"PVB 胶片只有 {_mm(cfg.pvb_step)}mm 的整数倍"
                           f"（{_list_mm(cfg.pvb_step * n for n in range(1, 7))}……）")
    for s in spec.spacers:
        t = float(s.mm or 0)
        if t <= 0:
            continue
        if t < cfg.spacer_min - cfg.tol or t > cfg.spacer_max + cfg.tol:
            name = f"中空层 {_mm(t)}mm"
            if name not in layers:
                layers.append(name)
                why.append(f"中空层按 {_mm(cfg.spacer_min)}～{_mm(cfg.spacer_max)}mm 算")
    return tuple(layers), tuple(why)


def check(pieces, settings: dict | None = None) -> list[Finding]:
    """一单里每一种产品（`products.Piece` 的列表）：世上没有的那几种，一种一条。同名的几份来源只摆第一份
    （出处那一格写第一份，行数加在一起）。开关关着、没有产品回空表。"""
    cfg = settings_of(settings)
    if not cfg.enabled or not pieces:
        return []
    from bll.inbox import products as pm
    from bll.inbox.checklist import norm_text

    out: dict = {}
    for prod in pm.products(pieces):
        name = str(prod.name or "").strip()
        if not name:
            continue
        key = norm_text(name)
        hit = out.get(key)
        if hit is not None:
            out[key] = Finding(config=hit.config, layers=hit.layers, why=hit.why, source=hit.source,
                               file_id=hit.file_id, quote=hit.quote, lines=hit.lines + int(prod.lines or 0))
            continue
        layers, why = check_config(name, cfg)
        if not layers:
            continue
        quote = next((str(p.quote or "") for p in pieces if norm_text(p.name) == key and p.quote), "") or name
        out[key] = Finding(config=name, layers=layers, why=why, source=str(prod.source or ""),
                           file_id=prod.file_id, quote=quote, lines=int(prod.lines or 0))
    return list(out.values())


def summary_text(found) -> str:
    """顶上那一句里的一截（数据）：「不存在的玻璃 2 种」。没有回空串。"""
    found = list(found or ())
    return f"{GROUP} {len(found)} 种" if found else ""


#: 页签上那一组的名字（不带数：组的收放按它记）
GROUP = "不存在的玻璃"


def followup_lines(found) -> list[str]:
    """复制追问清单里那几行：一种一行「- 配置：哪几层」。没有回空表。"""
    found = list(found or ())
    if not found:
        return []
    return ["下面几种玻璃没有这样的规格，请确认："] + [f"- {f.config}：{f.layer_text}" for f in found]


__all__ = ["DEFAULTS", "Finding", "GROUP", "check", "check_config", "enabled", "followup_lines", "settings_of",
           "summary_text"]
