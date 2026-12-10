# -*- coding: utf-8 -*-
"""加工图（插件出的「一片一张详图」）→ 玻璃尺寸表 xlsx：员工手出的那张表的样子，零模型（2026-11-09，天津武清区示范区）。

**由来**：用户「目前 excel 表是正确的尺寸，往后需要直接根据图纸出表」。员工那份《天津武清区示范区.xlsx》一份图纸一张工作表，
列是「配置 | 编号 | 弯钢半径 | 宽（弧长） | 高 | 数量 | 面积」，配置一种一组（A 列合并），面积是公式 `=MAX(宽*高/1000000,0.5)*数量`，
合计一行 `=SUM`，S 弧那几片排在合计下面、不算在合计里。整理页「转 Excel」第二个框里的「玻璃尺寸表（加工图）」出的就是这一张
（`planner.DETAIL_TAKEOFF`），明言AI 的 `convert_file`（layout=detail_takeoff）也走这里（`bll/ai/convert_more`）。

**每一格从哪来**（全是确定性的，铁律 1）：
- 编号、数量、宽、高、弯钢半径、异形：`bll/dwg/detail_frames`（每片外框角上的编号小表 + 框里的尺寸标注）。
  **数照图上印出来的字写**（2026-11-09 复核 takeoff-1）：宽、高是那条标注图上印的数（2P / 4P / 第五份的标注样式整数显示，
  图上印「300」「5844」，组码 42 是 300.3121 / 5843.9015——原先一律留一位小数写成 300.3，与员工表、与图上印的字都对不上）；
  弯钢半径那一格写图上印出来的原文（`radius_text`：1F 印「R3750.0」就写「R3750.0」、4P 印「R400」就写「R400」），没有原文才写「R」+ 数——
  ARC_DIMENSION（弧长标注）没配上半径标注、半径是按它自带的圆心量出来的那种（`DetailPiece.radius_from_center`）图上没印，写「R」+ 数，
  备注里带上读图那一层那句「半径是按弧长标注的圆心量出来的，图上没印」（2026-11-09 第二轮复核口径 4）。
  编号表上数量那一格空着、写的不是数的那一片照读、数量那一格空着（`qty` 是 None，读图那一层第二轮复核口径 3），备注里带上那一句。
  弯玻璃的宽是外面那一面的弧长（员工表头写的就是「宽（弧长）」）；异形接在编号后面「/异形」（员工那份写「；异形」，2026-12-07 用户拍板编号记号一律用「/」）。
- **配置**：图上写着的配置在节点图里（「12钢化Low-e+12Ar+12钢化+12Ar+12钢化（双中空全超白玻璃)」「8钢化+1.52Pvb+8钢化（夹层镀膜玻璃）」），
  哪一片用哪一套两条认法（`_assign`）：**厚度**——每一片剖面上标着玻璃总厚（1103：中空那套 60、夹层 18；弯玻璃再加内外两面的半径差），
  图上每一套配置各层厚度加起来，对得上**恰好一套**的就是它（12+12+12+12+12=60、8+1.52+8=17.52≈18）；**同一排**——画图人把配置写在
  每一排详图的最左边，这一片外框的上下沿之间写着的配置恰好一套就是它（2P 的剖面没标厚度，靠这一条）。两条都认出来却不一样不填。
  图上只写着一套配置、或按同一排认出一套时，**剖面上标了厚度而那一套的总厚对不上，也不填**（2026-11-09 复核 takeoff-3：60 的中空片
  原先照写成 17.52 的夹层配置，表上是一个看着对的错配置，铁律 3），写「未提供」、备注里写清剖面厚度与那一套的总厚；
  剖面没标厚度的照「只有一套 / 同一排」填（1F玻璃加工图只写着一套）。图上一套都没写，配置写「未提供」（铁律 3）。
  认「像一套配置」的词表与厚度对得上的容差（缺省 max(1 mm, 3%)）在 `config/formats.yaml` 的 `detail_takeoff` 段，代码层 `DEFAULTS` 同值，
  出一张表读一次（铁律 4，2026-11-09 第二轮复核）。
  同一套配置图上写了两遍、括号一全角一半角，算一套（按 NFKC 去空白比，表上照第一次见到的原文写，2026-11-09 复核 takeoff-12）。
  弯玻璃把「钢化」「半钢化」写成「弯钢化」「弯半钢化」（员工表上就是这么写的；已经写了「弯」的不再加，2026-11-09 复核 takeoff-6）。
- **S 弧**（平面上几段半径不一样的弧 `multi_arc`、或弧没标全 `arc_incomplete`，`DetailPiece.s_arc`）：员工把这几片单列一组、配置后面写「S弧」、
  宽高空着、**排在合计那一行下面、不算在合计里**；这里照办，每一段弧长与半径、高写进「备注」，一个字不丢。
  只有一段弧、没配上半径的，与几段弧不同心的，**不是 S 弧**（2026-11-09 复核 takeoff-7）：照普通弯玻璃一行写，宽写读出来的弧长（读得出的话）、
  半径空着、备注写原因，照常算面积。
- 面积：本厂资料配了最低计费面积（`statement.min_area_m2`，锦绣前程 0.5）就是 `=MAX(宽*高/1000000,最低)*数量`，没配就是实际面积；
  公式格把算好的值一起写进去（`bll/xlsx_cache`，手机、微信预览不算公式）。宽或高缺一样不写公式。
- **合计**（2026-11-09 复核 takeoff-4，同 2026-09-17 对账单那条「=SUM 只在每一行都算得出来时才写」）：合计那一行的数量只在合计上面每一行
  数量都读出来时才写，面积只在每一行面积都算得出来时才写；算不出的那一格空着（不把缺的当 0、不悄悄少算），合计行备注点名是哪几片缺什么。
  合计上面一行都没有（全是 S 弧）时那两格空着，不写 0。数量没读出来的那几片说明页另记一句「N 片数量没读出来」。

**员工表上有、这里没有的**：「位置」（东立面 / 下沉庭院，图上没写）；「反弯」（`detail_frames` 文件头：图上没有确定的依据）。
备注一列是程序加的（几条竖边、S 弧每一段、配置为什么没对上），员工表上没有。

**界面上那一句只说结果**（2026-11-09 复核 takeoff-5，铁律 12 与 2026-10-15）：「共 N 种编号 M 块（K 份图纸）」，每一片数量都读出来了才说
「M 块」；有图纸没读成的接一句「没读成的：文件：原因。」。几片配置没认上、几片 S 弧只写进产物的说明页与合计行备注。
说明页「读了哪几份图纸」只列读成了的，没读成的另起几行写原因（2026-11-09 复核 takeoff-10）。
工作表名、说明页、进度、产物名用框里显示的名字（`names=`，云端取回的件本机按内容寻址叫一串哈希，2026-11-09 复核 takeoff-2）；
缺省产物名撞上已有的文件接「_2」（`exports.fresh_path`，网页版同一家公司几个人共用一个导出目录，2026-11-09 复核 takeoff-9）；
工作表名去重不分大小写（Excel 不分）、「说明」那张先占着名字（2026-11-09 复核 takeoff-11）。

零 Qt；连库只为登记产物（连不上照样出表，只是不登记）。
"""
from __future__ import annotations

import logging
import math
import os
import re
import unicodedata
from collections import OrderedDict
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

from bll import errtext
from bll.formats.glass_no_marks import base_of as base_no
from bll.formats.glass_no_marks import tidy as tidy_no
from bll.numfmt import fmt_num

log = logging.getLogger(__name__)

#: 表头（照员工那张表；最后一列「备注」是程序加的）
HEADERS = ("配置", "编号", "弯钢半径", "宽（弧长）", "高", "数量", "面积", "备注")
#: 列宽（照员工那张表量的，备注那一列放宽）
WIDTHS = (50.0, 26.0, 12.0, 12.0, 10.0, 8.0, 12.0, 46.0)
NO_CONFIG = "未提供"
S_ARC = "S弧"
STOPPED = "已停下来了，这一次没有出文件。"
#: 说明页的表名（图纸叫这个名字时图纸那张让开，2026-11-09 复核 takeoff-11）
INFO_SHEET = "说明"

#: 认配置、按剖面厚度对配置的那几格（铁律 4，2026-11-09 第二轮复核：原先写死在代码里，厂里改不了）。进 `config/formats.yaml` 的
#: `detail_takeoff` 段，**代码层同值**——升级上来的机器上 formats.yaml 是装机那天铺的，读不到新增的这一段（`settings` 现读现用，
#: 出一张表读一次）。`glass_words`：图上一条字几层用「+」接起来、每层开头是数、**而且带这几个字之一**才算一套配置；
#: `thickness_tol_mm` / `thickness_tol_ratio`：剖面上标的厚度与一套配置各层厚度之和差不到 max(毫米, 比例 × 总厚) 算对得上
#: （8+1.52+8 = 17.52 对剖面上的 18）。
DEFAULTS: dict = {
    "glass_words": ["钢化", "玻璃", "Low", "LOW", "low", "PVB", "Pvb", "pvb", "SGP", "Ar", "中空", "夹层", "夹胶", "超白", "白玻"],
    "thickness_tol_mm": 1.0,
    "thickness_tol_ratio": 0.03,
}
#: 两格容差写得出的上限：超过就当写坏了、按缺省（容差大到这个份上，哪一套配置都「对得上」，等于不认厚度）
_TOL_MAX = {"thickness_tol_mm": 50.0, "thickness_tol_ratio": 0.5}
_LEAD_NUM_RE = re.compile(r"^\s*(\d+(?:\.\d+)?)")
#: 弯玻璃的配置前面写「弯」：「半钢化」前面不是「弯」、「钢化」前面不是「弯」也不是「半」（「弯半钢化」里面那个「钢化」
#: 不再加一个「弯」，2026-11-09 复核 takeoff-6）
_TEMPER_RE = re.compile(r"(?<!弯)半钢化|(?<![弯半])钢化")
#: Windows 文件名里不许出现的字符（产物名用框里显示的名字时换掉）
_BAD_NAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def settings(cfg: dict | None = None) -> dict:
    """`config/formats.yaml` 的 `detail_takeoff` 段，现读现用（改完下一次出表就生效）；没有这一段、写坏的那一格（词表不是一串字、
    容差不是 0～上限之间的数）按 `DEFAULTS`，不拦出表。`cfg` 给了就用它、不去读文件。"""
    out = {k: (list(v) if isinstance(v, list) else v) for k, v in DEFAULTS.items()}
    raw = cfg
    if raw is None:
        try:
            from bll.config import load_formats_config

            raw = (load_formats_config() or {}).get("detail_takeoff") or {}
        except Exception:  # noqa: BLE001 - 配置读不出就按缺省
            raw = {}
    if not isinstance(raw, dict):
        return out
    words = raw.get("glass_words")
    if isinstance(words, (list, tuple)):
        got = [str(w).strip() for w in words if not isinstance(w, bool) and isinstance(w, (str, int, float))]
        got = [w for w in got if w]
        if got:
            out["glass_words"] = list(dict.fromkeys(got))
    for key, hi in _TOL_MAX.items():
        value = raw.get(key)
        if value is None or isinstance(value, bool):
            continue
        try:
            num = float(value)
        except (TypeError, ValueError):
            continue
        if math.isfinite(num) and 0.0 <= num <= hi:
            out[key] = num
    return out


def _tol(params: dict | None) -> tuple[float, float]:
    p = params or DEFAULTS
    return float(p["thickness_tol_mm"]), float(p["thickness_tol_ratio"])


def config_thickness(config: str) -> float | None:
    """一套配置各层的厚度加起来（「12钢化Low-e+12Ar+12钢化」→ 36；「8钢化+1.52Pvb+8钢化」→ 17.52）。有一层开头不是数回 None。"""
    parts = [p for p in re.split(r"[+＋]", str(config or "")) if p.strip()]
    if len(parts) < 2:
        return None
    total = 0.0
    for part in parts:
        m = _LEAD_NUM_RE.match(part)
        if not m:
            return None
        total += float(m.group(1))
    return round(total, 2)


def _is_config(text: str, words) -> bool:
    """`words` 是 `settings()["glass_words"]`（调用方读一次交下来，一份图纸几千条字不每条都去读配置）。"""
    s = re.sub(r"\s+", "", str(text or ""))
    return ("+" in s or "＋" in s) and any(w in s for w in words) and config_thickness(s) is not None


def _config_key(text: str) -> str:
    """认「是不是同一套配置」用的那把钥匙：NFKC（全角括号折成半角）再去空白（2026-11-09 复核 takeoff-12）。"""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(text or "")))


def config_texts(texts, params: dict | None = None) -> list[str]:
    """图上写着的几套配置（去重，照图上的先后）：几层用「+」接起来、每层开头是数、带玻璃字样（`glass_words`）的一整条字。
    同一套写了两遍、括号一全角一半角的算一套，表上照第一次见到的原文写。`params` 是 `settings()`（没给就现读一次）。"""
    words = (params or settings())["glass_words"]
    out: list[str] = []
    seen: set[str] = set()
    for t in texts or []:
        s = re.sub(r"\s+", "", str(getattr(t, "text", t) or ""))
        if not _is_config(s, words):
            continue
        key = _config_key(s)
        if key in seen:
            continue
        seen.add(key)
        out.append(s)
    return out


def config_marks(texts, configs: list[str] | None = None, params: dict | None = None) -> list[tuple[str, str, float]]:
    """图上每一条配置字：(配置, 布局, 纵坐标)——按「同一排」认配置用（见 `_assign`）。
    给了 `configs`（`config_texts` 的结果）就把每一条换成那一份里同一套的原文（写法只差全角半角的也认成一套）。"""
    words = (params or settings())["glass_words"]
    canon = {_config_key(c): c for c in (configs or [])}
    out = []
    for t in texts or []:
        s = re.sub(r"\s+", "", str(getattr(t, "text", "") or ""))
        y = getattr(t, "y", None)
        if y is not None and _is_config(s, words):
            out.append((canon.get(_config_key(s), s), str(getattr(t, "space", "") or "Model"), float(y)))
    return out


def curved_config(config: str) -> str:
    """弯玻璃的配置：「钢化」「半钢化」前面写「弯」（员工表「12弯钢化Low-e+12Ar+12弯钢化…」）；已经写了的不再加。"""
    return _TEMPER_RE.sub(r"弯\g<0>", str(config or ""))


@dataclass
class Row:
    config: str
    no: str
    radius: float | None
    width: float | None
    height: float | None
    qty: int | None
    note: str
    sort: tuple = ()
    #: 弯钢半径那一格写的字：图上印出来的原文（「R3750.0」），没有原文是空串（写的时候按 radius 补「R」+ 数）
    radius_text: str = ""
    #: S 弧那一片：排在合计下面、不算在合计里
    s_arc: bool = False
    #: 读图那一层的那一片（`detail_frames.DetailPiece`；图纸清单拿它对编号对照图上的圈）
    piece: object = None
    #: 异形片几条贴外框的边不一样长时的宽1、宽2…、高1、高2…（2026-11-24，`DetailPiece.box_widths / box_heights`）；
    #: 只有一个值的空着。最大的那个恒等于 `width` / `height`（面积照旧按它算）
    widths: list = field(default_factory=list)
    heights: list = field(default_factory=list)

    def width_cells(self) -> list:
        return list(self.widths) or ([self.width] if self.width is not None else [])

    def height_cells(self) -> list:
        return list(self.heights) or ([self.height] if self.height is not None else [])

    @property
    def radius_cell(self) -> str | None:
        if self.radius_text:
            return self.radius_text
        return f"R{fmt_num(self.radius)}" if self.radius else None


@dataclass
class SheetPlan:
    title: str
    file: str
    groups: "OrderedDict[str, list[Row]]" = field(default_factory=OrderedDict)
    notes: list[str] = field(default_factory=list)
    unmatched: int = 0
    s_arcs: int = 0

    @property
    def rows(self) -> list[Row]:
        return [r for g in self.groups.values() for r in g]


def _natural(text: str) -> tuple:
    return tuple(int(x) if x.isdigit() else x for x in re.split(r"(\d+)", str(text or "")))


def row_spans(pieces) -> dict:
    """每一片在哪一排：外框上下沿互相搭着的一串框算一排（同一个布局里），回 {id(片): (这一排的下沿, 上沿)}。
    2P 的栏杆那一排矮的框在下、高的往上长，一个搭一个——只看这一片自己的框，高的那几片够不着写在最左边的那条配置字。"""
    out: dict = {}
    by_space: dict = {}
    for d in pieces:
        by_space.setdefault(str(getattr(d, "space", "") or "Model"), []).append(d)
    for items in by_space.values():
        items = sorted(items, key=lambda d: d.frame[1])
        group: list = []
        lo = hi = None
        for d in items + [None]:
            if d is not None and (hi is None or d.frame[1] <= hi):
                group.append(d)
                lo = d.frame[1] if lo is None else min(lo, d.frame[1])
                hi = d.frame[3] if hi is None else max(hi, d.frame[3])
                continue
            for g in group:
                out[id(g)] = (lo, hi)
            if d is not None:
                group, lo, hi = [d], d.frame[1], d.frame[3]
    return out


def _fits(config: str, thick: dict[str, float], have: list[float], tol: tuple[float, float] | None = None) -> bool:
    """剖面上标的厚度（或内外两面的半径差）里有一个对得上这一套的总厚：差不到 max(毫米, 比例 × 总厚)，
    两个数是 `settings()` 的 `thickness_tol_mm` / `thickness_tol_ratio`（缺省 max(1 mm, 3%)）。"""
    mm, ratio = tol if tol is not None else _tol(None)
    total = thick.get(config) or 0.0
    return bool(total) and any(abs(t - total) <= max(mm, ratio * total) for t in have)


def _assign(piece, configs: list[str], thick: dict[str, float], marks, row=None,
            tol: tuple[float, float] | None = None) -> tuple[str, str]:
    """这一片的配置：(配置原文或空串, 没认上的原因)。两条认法（见文件头），都是确定性的：
    1. **厚度**：剖面上标的玻璃总厚对得上恰好一套配置的各层厚度之和；
    2. **同一排**：这一片所在那一排（`row_spans`，没给就是它自己的外框）的上下沿之间、同一个布局里写着的配置字恰好一套——
       画图人把配置写在每一排详图的最左边（2P：中空那套和第一排「玻璃-xx」同一高度、夹层那套和第二排栏杆同一高度；
       1103 节点图也摆在各自那一排）。
    两条都认出来却不一样就不填（说清两条各认的是哪套）；一条都没认出来也不填。
    图上只写着一套、或只按同一排认出一套时：剖面上标了厚度而那一套的总厚对不上，不填（2026-11-09 复核 takeoff-3）。"""
    if not configs:
        return "", "图上没写配置"
    have = list(getattr(piece, "thickness", None) or [])
    said = "、".join(fmt_num(x) for x in have[:3])
    if len(configs) == 1:
        only = configs[0]
        if have and not _fits(only, thick, have, tol):
            return "", (f"剖面上标的厚度是 {said}，图上写着的那一套「{only}」总厚 {fmt_num(thick.get(only))}，对不上")
        return only, ""
    by_thick = [c for c in configs if _fits(c, thick, have, tol)]
    lo, hi = row if row is not None else (getattr(piece, "frame", None) or (0.0, 0.0, 0.0, 0.0))[1::2]
    space = str(getattr(piece, "space", "") or "Model")
    by_row = list(dict.fromkeys(s for s, sp, y in marks if sp == space and lo <= y <= hi))
    t = by_thick[0] if len(by_thick) == 1 else ""
    w = by_row[0] if len(by_row) == 1 else ""
    if t and w and t != w:
        return "", f"按剖面厚度是「{t}」，这一排写着的是「{w}」"
    if t:
        return t, ""
    if w:
        if have and not _fits(w, thick, have, tol):
            return "", f"这一排写着「{w}」（总厚 {fmt_num(thick.get(w))}），剖面上标的厚度是 {said}，对不上"
        return w, ""
    if not have and not by_row:
        return "", f"图上写着 {len(configs)} 种配置，这一片的剖面没标厚度、这一排也没写配置"
    if len(by_thick) > 1 or len(by_row) > 1:
        return "", f"图上写着的 {len(configs)} 种配置里对得上这一片的不止一种"
    return "", (f"剖面上标的厚度（{said}）和图上写着的 {len(configs)} 种配置都对不上" if have
                else f"图上写着 {len(configs)} 种配置，这一片的剖面没标厚度")


def assign_configs(read, params: dict | None = None) -> dict:
    """一份图纸（`service.open_drawing_full` 读好的）每一片详图的配置：{id(片): (配置原文或空串, 没认上的原因)}。
    出表（`plan_sheet`）与图纸清单的玻璃清单（`drawing_sheets`）用同一份认法，两份产物上同一片的配置不会两样。
    `params` 是 `settings()`（没给就现读一次）。"""
    p = params or settings()
    details = getattr(read, "details", None)
    pieces = list(getattr(details, "pieces", None) or [])
    doc = getattr(read, "doc", None)
    texts = getattr(doc, "texts", None) or []
    configs = config_texts(texts, p)
    marks = config_marks(texts, configs, p)
    thick = {c: config_thickness(c) or 0.0 for c in configs}
    spans = row_spans(pieces)
    tol = _tol(p)
    return {id(d): _assign(d, configs, thick, marks, spans.get(id(d)), tol) for d in pieces}


def plan_sheet(path: Path, read, name: str = "", params: dict | None = None) -> SheetPlan:
    """一份图纸（`service.open_drawing_full` 读好的）→ 一张表的排法。`name` 是框里显示的名字（空着用路径的文件名）；
    `params` 是 `settings()`（没给就现读一次）。"""
    p = params or settings()
    shown = str(name or "").strip() or Path(path).name
    plan = SheetPlan(title=Path(shown).stem or shown, file=shown)
    details = getattr(read, "details", None)
    pieces = list(getattr(details, "pieces", None) or [])
    plan.notes.extend(getattr(details, "notes", None) or [])
    doc = getattr(read, "doc", None)
    configs = config_texts(getattr(doc, "texts", None) or [], p)
    thick = {c: config_thickness(c) or 0.0 for c in configs}
    assigned = assign_configs(read, p)
    rows: list[tuple[tuple, Row]] = []
    for d in pieces:
        cfg, why = assigned.get(id(d), ("", ""))
        notes: list[str] = []
        if why:
            plan.unmatched += 1
            notes.append("配置没认上：" + why)
        s_arc = bool(getattr(d, "s_arc", False))
        shown_cfg = curved_config(cfg) if (cfg and d.curved) else cfg
        no = d.glass_no
        if s_arc:
            # 宽、高、半径照员工的写法空着；读图那一层说的（几段弧各多长多少半径 / 只标了哪一段）与高一个字不丢地写进备注
            plan.s_arcs += 1
            shown_cfg = (shown_cfg or NO_CONFIG) + S_ARC
            notes.extend(d.flags)
            if d.height is not None:
                notes.append(f"高 {fmt_num(d.height)}")
            width = height = radius = None
            radius_text = ""
        else:
            if d.shape == "异形":
                # 2026-12-07 起编号后面的记号一律用「/」（`glass_no_marks`）
                no = tidy_no(no, add=["异形"])
            notes.extend(d.flags)
            # 宽、高、半径是图上印出来的那个数（`detail_frames` 已经按每条标注自己的精度读好），原样写，不再取一位小数
            width, height, radius = d.width, d.height, d.radius
            radius_text = str(getattr(d, "radius_text", "") or "") if radius else ""
        sides = ([], []) if s_arc else (list(getattr(d, "box_widths", None) or []),
                                        list(getattr(d, "box_heights", None) or []))
        if d.remark:
            notes.insert(0, d.remark)
        key_cfg = shown_cfg or NO_CONFIG
        order = (2 if s_arc else (1 if not cfg else 0), -thick.get(cfg, 0.0), 1 if d.curved else 0, key_cfg)
        rows.append((order, Row(config=key_cfg, no=no, radius=radius, width=width, height=height, qty=d.qty,
                                note="；".join(dict.fromkeys(n for n in notes if n)), sort=_natural(d.glass_no),
                                radius_text=radius_text, s_arc=s_arc, piece=d, widths=sides[0], heights=sides[1])))
    rows.sort(key=lambda kr: (kr[0], kr[1].sort))
    for _order, row in rows:
        plan.groups.setdefault(row.config, []).append(row)
    return plan


def _sheet_title(stem: str, used: set) -> str:
    """工作表名：去掉 Excel 不许的字、截到 31 个字；重名（不分大小写，Excel 与 openpyxl 都不分）接「(2)」。
    `used` 里放的是 casefold 过的名字（「说明」那张先占着，2026-11-09 复核 takeoff-11）。"""
    base = re.sub(r"[\[\]:*?/\\]", "_", stem).strip() or "图纸"
    base = base[:31]
    title, n = base, 2
    while title.casefold() in used:
        tail = f"({n})"
        title = base[:31 - len(tail)] + tail
        n += 1
    used.add(title.casefold())
    return title


def _row_area(row: Row, min_area: float):
    """这一行的面积（Decimal，没取整）；宽、高、数量缺一样回 None。"""
    from bll.formats import price_fill

    if row.width is None or row.height is None or row.qty is None:
        return None
    return price_fill.billing_area(row.height, row.width, row.qty, min_area)


def _lacks(row: Row) -> str:
    """这一行缺什么（合计行备注点名用）：「宽」「高、数量」……；不缺回空串。"""
    gone = [zh for zh, v in (("宽", row.width), ("高", row.height), ("数量", row.qty)) if v is None]
    return "、".join(gone)


def total_note(body: list[Row], areas: list, s_arcs: int, *, qty_ok: bool, area_ok: bool) -> str:
    """合计那一行的备注：哪几片缺什么、合计哪一格因此没写；S 弧几片排在下面、不算在合计里。没有要说的回空串。
    `areas` 与 `body` 一一对上（`_row_area` 的结果）。"""
    bits: list[str] = []
    lacking = [f"{base_no(r.no)} " +(f"缺{_lacks(r)}" if _lacks(r) else "算不出面积")
               for r, a in zip(body, areas) if a is None or r.qty is None]
    if lacking:
        blank = "合计数量与面积都没写" if not qty_ok else ("合计面积没写" if not area_ok else "")
        bits.append("、".join(lacking) + (f"，{blank}" if blank else ""))
    if s_arcs:
        bits.append(f"S弧 {s_arcs} 片排在下面，没写尺寸，不算在合计里")
    return "；".join(bits)


def write_xlsx(plans: list[SheetPlan], out: Path, *, min_area: float, files: list[str],
               notes: list[str], whys: list[tuple[str, str]] | None = None) -> Path:
    """几张表 + 一张「说明」写进一份 xlsx。面积、合计写公式，算好的值一起写进去。
    `files` 是读成了的那几份图纸的名字；`whys` 是没读成的 (名字, 原因)，说明页另起几行写（2026-11-09 复核 takeoff-10）。"""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, Side
    from openpyxl.utils import get_column_letter

    from bll.xlsx_cache import fill_cached_values

    wb = Workbook()
    wb.remove(wb.active)
    thin = Side(style="thin")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    font = Font(name="宋体", size=11)
    center = Alignment(horizontal="center", vertical="center", wrap_text=True)
    left = Alignment(horizontal="left", vertical="center", wrap_text=True)
    used: set = {INFO_SHEET.casefold()}
    cached: dict[str, dict[str, float]] = {}
    any_sided = False

    def put_rows(ws, cfg: str, rows: list[Row], r: int, values: dict, cols: "_Cols") -> int:
        first = r
        L = get_column_letter
        for row in rows:
            ws.cell(row=r, column=1, value=cfg if r == first else None)
            ws.cell(row=r, column=2, value=row.no)
            ws.cell(row=r, column=3, value=row.radius_cell)
            for k, v in enumerate(row.width_cells()[:cols.nw]):
                ws.cell(row=r, column=cols.w0 + k, value=v)
            for k, v in enumerate(row.height_cells()[:cols.nh]):
                ws.cell(row=r, column=cols.h0 + k, value=v)
            ws.cell(row=r, column=cols.qty, value=row.qty)
            area = None if row.s_arc else _row_area(row, min_area)
            if area is not None:
                # 分了列时宽、高取那几格里最大的（= 这一片的宽高，面积一个数不变，2026-11-24）
                w = (f"{L(cols.w0)}{r}" if cols.nw == 1
                     else f"MAX({L(cols.w0)}{r}:{L(cols.w0 + cols.nw - 1)}{r})")
                h = (f"{L(cols.h0)}{r}" if cols.nh == 1
                     else f"MAX({L(cols.h0)}{r}:{L(cols.h0 + cols.nh - 1)}{r})")
                q = f"{L(cols.qty)}{r}"
                if min_area > 0:
                    ws.cell(row=r, column=cols.area, value=f"=MAX({w}*{h}/1000000,{fmt_num(min_area)})*{q}")
                else:
                    ws.cell(row=r, column=cols.area, value=f"={w}*{h}/1000000*{q}")
                values[f"{L(cols.area)}{r}"] = float(area)
            ws.cell(row=r, column=cols.note, value=row.note or None)
            r += 1
        if r - first > 1:
            ws.merge_cells(start_row=first, start_column=1, end_row=r - 1, end_column=1)
        return r

    for plan in plans:
        title = _sheet_title(plan.title, used)
        ws = wb.create_sheet(title)
        values: dict[str, float] = {}
        cached[ws.title] = values
        cols = _Cols.of(plan.rows)
        any_sided = any_sided or cols.sided
        for c, (head, width) in enumerate(cols.headers(), start=1):
            ws.cell(row=1, column=c, value=head)
            ws.column_dimensions[get_column_letter(c)].width = width
        body = [(cfg, rows) for cfg, rows in plan.groups.items() if rows and not rows[0].s_arc]
        tail = [(cfg, rows) for cfg, rows in plan.groups.items() if rows and rows[0].s_arc]
        r = 2
        for cfg, rows in body:
            r = put_rows(ws, cfg, rows, r, values, cols)
        last = r - 1
        body_rows = [row for _cfg, rows in body for row in rows]
        areas = [_row_area(row, min_area) for row in body_rows]
        qty_ok = bool(body_rows) and all(row.qty is not None for row in body_rows)
        area_ok = bool(body_rows) and all(a is not None for a in areas)
        ql, al = get_column_letter(cols.qty), get_column_letter(cols.area)
        ws.cell(row=r, column=1, value="合计")
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=cols.qty - 1)
        if qty_ok:
            ws.cell(row=r, column=cols.qty, value=f"=SUM({ql}2:{ql}{last})")
            values[f"{ql}{r}"] = float(sum(row.qty for row in body_rows))
        if area_ok:
            ws.cell(row=r, column=cols.area, value=f"=SUM({al}2:{al}{last})")
            values[f"{al}{r}"] = float(sum(areas, Decimal(0)))
        note = total_note(body_rows, areas, sum(len(rows) for _cfg, rows in tail), qty_ok=qty_ok, area_ok=area_ok)
        ws.cell(row=r, column=cols.note, value=note or None)
        total_row = r
        r += 1
        # S 弧那几片照员工的样子排在合计下面（2026-11-09 复核 takeoff-4），不进合计
        for cfg, rows in tail:
            r = put_rows(ws, cfg, rows, r, values, cols)
        for row_cells in ws.iter_rows(min_row=1, max_row=max(total_row, r - 1), max_col=cols.note):
            for cell in row_cells:
                cell.font = font
                cell.border = border
                cell.alignment = left if cell.column in (1, cols.note) and cell.row > 1 else center
    info = wb.create_sheet(INFO_SHEET)
    lines = [("读了哪几份图纸", "、".join(files))]
    for plan in plans:
        bits = [f"{len(plan.rows)} 片"]
        no_qty = sum(1 for r in plan.rows if r.qty is None)
        if no_qty:
            # 编号表上数量那一格空着 / 写的不是数（2026-11-09 第二轮复核口径 3：这一片照读、数量记空）
            bits.append(f"{no_qty} 片数量没读出来")
        if plan.unmatched:
            bits.append(f"{plan.unmatched} 片配置没认上")
        if plan.s_arcs:
            bits.append(f"{plan.s_arcs} 片 S弧")
        lines.append((plan.file, "，".join(bits)))
        lines.extend((plan.file, n) for n in plan.notes)
    for name, why in whys or []:
        lines.append((name, f"没读成：{why}"))
    lines.extend(("", n) for n in notes)
    lines.append(("面积", f"按最低计费面积 {fmt_num(min_area)} ㎡ 算（本厂资料）" if min_area > 0 else "按实际面积算"))
    if any_sided:
        lines.append(("宽1、宽2…、高1、高2…", SIDES_NOTE))
    for i, (a, b) in enumerate(lines, start=1):
        info.cell(row=i, column=1, value=a)
        info.cell(row=i, column=2, value=b)
    info.column_dimensions["A"].width = 40
    info.column_dimensions["B"].width = 90
    out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(out))
    try:
        fill_cached_values(out, cached)
    except Exception:  # noqa: BLE001 - 补不上值不影响公式本身（Excel / WPS 打开时自己算）
        log.exception("玻璃尺寸表：补公式的值失败 %s", out)
    return out


#: 分了列时说明页那一句（2026-11-24）：加工详图的高1、高2… 是正面那几条整高竖边的标注，从左到右
SIDES_NOTE = ("异形玻璃几条贴着外框的边不一样长时各写一列（宽1、宽2…，高1、高2…，高从左到右），照图上的尺寸标注；"
              "最大的那个就是宽、高，面积按它算。矩形只填宽1、高1。")


@dataclass
class _Cols:
    """一张表的列位：这一张里有一片要几个宽 / 几个高就排几列（2026-11-24）；一片都不分的表与原先逐字一样。"""

    nw: int = 1
    nh: int = 1

    @classmethod
    def of(cls, rows: list[Row]) -> "_Cols":
        return cls(nw=max([1] + [len(r.widths) for r in rows]), nh=max([1] + [len(r.heights) for r in rows]))

    @property
    def sided(self) -> bool:
        return self.nw > 1 or self.nh > 1

    @property
    def w0(self) -> int:
        return 4

    @property
    def h0(self) -> int:
        return 4 + self.nw

    @property
    def qty(self) -> int:
        return 4 + self.nw + self.nh

    @property
    def area(self) -> int:
        return self.qty + 1

    @property
    def note(self) -> int:
        return self.qty + 2

    def headers(self) -> list[tuple[str, float]]:
        if not self.sided:
            return list(zip(HEADERS, WIDTHS))
        out = list(zip(HEADERS[:3], WIDTHS[:3]))
        out += ([(HEADERS[3], WIDTHS[3])] if self.nw == 1
                else [(f"宽{i}（弧长）" if i == 1 else f"宽{i}", WIDTHS[3]) for i in range(1, self.nw + 1)])
        out += ([(HEADERS[4], WIDTHS[4])] if self.nh == 1
                else [(f"高{i}", WIDTHS[4]) for i in range(1, self.nh + 1)])
        out += list(zip(HEADERS[5:], WIDTHS[5:]))
        return out


def _file_stem(name: str) -> str:
    """产物文件名里那一截：显示名去掉后缀、Windows 不许的字换成「_」。"""
    stem = _BAD_NAME_CHARS.sub("_", Path(str(name or "")).stem).strip().rstrip(".")
    return stem[:80] or "图纸"


def _reserve(base: Path) -> Path:
    """缺省产物名：过 `exports.fresh_path`（撞上已有的接「_2」），再当场独占建一个空文件占住名字——两份同名图纸同一秒转完时，
    后一份不会在「看名字空着」与「写进去」之间被前一份抢先、整份盖掉（网页版产物挂的是硬链接，盖掉了别人那份也跟着变）。"""
    from bll.exports import fresh_path

    for _ in range(200):
        cand = fresh_path(base)
        try:
            fd = os.open(str(cand), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            continue
        os.close(fd)
        return cand
    return fresh_path(base)


def _unlink(path: Path) -> None:
    try:
        path.unlink()
    except OSError:
        pass


def export_detail_takeoff_xlsx(path, *, conn=None, out_path: str | Path | None = None, order_id: int | None = None,
                               names=None, progress=None, should_stop=None) -> tuple[str, str]:
    """一份或几份加工图 → 玻璃尺寸表 xlsx。返回 (产物路径或空串, 一句结果)。不抛（铁律 6）；停下来不写半截文件。

    `names`：框里显示的名字，与 `path` 一一对上（工作表名、说明页、进度、产物名都用它；没给或空着的那几份用路径的文件名）。"""
    from bll import clock
    from bll.dwg import service
    from bll.exports import export_root

    paths = [Path(str(p)) for p in (path if isinstance(path, (list, tuple)) else [path]) if str(p).strip()]
    if not paths:
        return "", "没有选中任何图纸文件。"
    given = [str(n or "").strip() for n in (names if isinstance(names, (list, tuple)) else [names] if names else [])]
    shown = [(given[i] if i < len(given) and given[i] else p.name) for i, p in enumerate(paths)]
    stop = should_stop or (lambda: False)
    say = progress or (lambda _m: None)
    params = settings()                    # 认配置的词表与厚度容差：这一趟读一次（铁律 4，现读现用）
    plans: list[SheetPlan] = []
    whys: list[tuple[str, str]] = []
    notes: list[str] = []
    for p, name in zip(paths, shown):
        say(f"正在读「{name}」")
        read = service.open_drawing_full(p, should_stop=stop)
        if stop():
            return "", STOPPED
        if read.doc is None:
            whys.append((name, str(read.why or "读不出来").rstrip("。")))
            continue
        notes.extend(f"{name}：{w}" for w in (getattr(read.doc, "warnings", None) or []))
        plan = plan_sheet(p, read, name, params)
        if not plan.rows:
            whys.append((name, "没认出一片一张的加工详图（编号表 + 外框）"))
            continue
        plans.append(plan)
    if stop():
        return "", STOPPED
    if not plans:
        return "", ("；".join(f"{n}：{w}" for n, w in whys) + "。") if whys else "图上没认出加工详图。"
    try:
        from bll.company import statement_min_area

        min_area = float(statement_min_area() or 0.0)
    except Exception:  # noqa: BLE001 - 本厂资料读不出就按实际面积
        min_area = 0.0
    say("正在写表")
    if out_path:
        out = Path(out_path)
    else:
        stem = _file_stem(shown[0]) if len(paths) == 1 else f"{_file_stem(shown[0])}等{len(paths)}份"
        try:
            out = _reserve(export_root() / f"玻璃尺寸表_{stem}_{clock.stamp()}.xlsx")
        except OSError as exc:
            return "", f"表写不出去（{errtext.said(exc)}）。"
    try:
        written = write_xlsx(plans, out, min_area=min_area, files=[p.file for p in plans], notes=notes, whys=whys)
    except OSError as exc:
        if not out_path:
            _unlink(out)                     # 占名字那个空文件别留着
        return "", f"表写不出去（{errtext.said(exc)}）。"
    except Exception:
        if not out_path:
            _unlink(out)
        raise
    if conn is not None:
        try:
            from bll.store.stores import register_export

            register_export(conn, written, order_id=order_id, doc_kind="converted")
        except Exception:  # noqa: BLE001 - 登记失败不动摇导出本身
            log.exception("登记玻璃尺寸表失败：%s", written)
    return str(written), result_sentence(plans, [f"{n}：{w}" for n, w in whys])


def result_sentence(plans: list[SheetPlan], whys: list[str] | None = None) -> str:
    """一句结果：共 N 种编号 M 块（K 份图纸）[；没读成的：文件：原因。]。

    每一片数量都读出来了才说「M 块」（读不出的不当 0，2026-11-09 复核 takeoff-4）；几片配置没认上、几片 S 弧只写进产物的
    说明页与合计行备注（2026-11-09 复核 takeoff-5：铁律 12 与 2026-10-15 那一条——结果只说一句）。原因自带的句号去掉再接（takeoff-10）。"""
    rows = [r for p in plans for r in p.rows]
    said = f"共 {len(rows)} 种编号"
    if rows and all(r.qty is not None for r in rows):
        said += f" {sum(r.qty for r in rows)} 块"
    said += f"（{len(plans)} 份图纸）。"
    gone = [str(w).rstrip("。") for w in (whys or []) if str(w).strip()]
    if gone:
        said += "没读成的：" + "；".join(gone) + "。"
    return said
