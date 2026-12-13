"""绘图标准：一家公司画玻璃加工图的那套规矩（线、字、标注、固定说明、五金开口的尺寸）——数据、基线、校验、读写。

由来（2026-12-02）
------------------
用户：「现在需要手画图转绘CAD的功能，绘制的标准我会发给你，先按照我给你的来，以后会有公司需要以其他标准绘制，
所以要留一个口子给公司管理。」随后拍板：标准**只属于给标准的那一家**，存它自己的公司库（「AI 规矩」里程序执行的规则
`drawing_standard`，见 `bll/dwg/draw/company.py`），不进安装包；别的公司没配自己的标准之前用不了这个功能；
公司自己在设置页「绘图标准」里逐项改。

这一份里有什么
--------------
- `BASELINE`：**中性基线**。只放每家都说得通的东西——数据结构、两档线宽（玻璃线粗、标记线细）、虚线图案、字体、
  标注的通用尺寸、排版的系数、玻璃行业通用的几个词（水切线、成品图、放大图、室内、室外）。
  一家厂自己的东西（朝向说明的句子、片标签写法、「标」写在哪、彩釉说明、五金开口的尺寸、开口缺省怎么画）基线里是空的，
  只在那一家的标准里。基线有两个用处：给老标准补上后来新加的键（`merged`）；一家新公司在编辑器里「新建」时的起点。
- `FIELDS`：字段目录——每一格叫什么、是什么类型、允许的范围。**校验（`problems`）与设置页的逐项编辑器
  （`standard_form`）读同一份**，加一格只加这里一行。绘制引擎真读的才进目录（没人读的旋钮比没有旋钮糟）。
- `problems(d)`：人话的问题清单，空 = 能存。`lacks(d, needs)`：画这张图还缺标准里的哪几样。
- `scaled(d, k)`：`LENGTHS` 里那几格（字高、间距、箭头这些看着的大小）乘 `k`。带图框的标准（`frame.on`）里这些长度
  是按「长度基准比例」1:N 定的，出图挑出比例 1:S 之后乘 S / N（`bll/dwg/draw/frame.py`），纸上的字高才不随玻璃大小变。
- `loads` / `dumps`：从文件导入、导出（JSON；YAML 也收）。`fingerprint`：内容指纹——规则的正文里带着它，
  改任何一格都换指纹（规则中心的指纹只看标题与正文）。

口径
----
- 长度一律毫米（图是 1:1 毫米画的）；线宽是 CAD 的写法——百分之一毫米的整数，只许标准线宽表里的那几档；颜色是 ACI 色号。
- `merged` 不丢不认识的键：新版本写的标准被老版本读到、再存回去，新键还在。
- 零 Qt、不读库、不写文件。
"""

from __future__ import annotations

import copy
import hashlib
import json
from dataclasses import dataclass

SCHEMA = 1

#: CAD 认的线宽（百分之一毫米）
LINEWEIGHTS = (5, 9, 13, 15, 18, 20, 25, 30, 35, 40, 50, 53, 60, 70, 80, 90, 100)

#: 开口的两种画法：成品外形实线 / 切割外形实线 + 虚线水切线
OPENINGS = {"finished": "成品外形", "waterjet": "切割外形加水切线"}
#: 孔距标在哪：片内（孔排旁边）/ 片外（并进边上那一道）
HOLE_SPACINGS = {"inside": "片内", "outside": "片外"}
SIDES_W = {"bottom": "下", "top": "上"}
SIDES_H = {"left": "左", "right": "右"}
CORNERS = {"": "不写", "BL": "左下", "BR": "右下", "TL": "左上", "TR": "右上"}
DETAIL_SIDES = {"left": "左", "right": "右"}
#: 尺寸起止符号：斜划（建筑制图的画法，2026-12-02 起）/ 实心箭头（机械制图、AutoCAD 公制缺省样式 ISO-25 的画法，2026-12-13）
ARROWS = {"oblique": "斜划", "closed": "实心箭头"}
#: 图纸幅面（GB/T 14689）
PAPERS = {"A4": "A4", "A3": "A3"}

BASELINE: dict = {
    "schema": SCHEMA,
    "name": "",
    "dxf": {"version": "R2010", "lwdisplay": True},
    # 线：哪一类线画在哪一层、什么颜色、多粗。玻璃本身的线粗、标记线细（2026-12-02 用户：
    # 「想添加一个线宽的区分，不然标记线和图本身的线条分不出来」）
    "lines": {
        "glass": {"layer": "玻璃", "color": 7, "lw": 40},
        "waterjet": {"layer": "水切线", "color": 7, "lw": 40},
        "dim": {"layer": "标注", "color": 7, "lw": 13},
        "text": {"layer": "文字", "color": 7, "lw": 13},
        "hatch": {"layer": "填充", "color": 7, "lw": 13},
        "detail": {"layer": "放大图", "color": 7, "lw": 13},
        "section": {"layer": "示意", "color": 7, "lw": 13},
        "frame": {"layer": "图框", "color": 7, "lw": 50},
    },
    # 虚线一划多长、空多长（毫米）。两米的玻璃上划太短看着就是实线
    "hidden": {"dash": 40.0, "gap": 20.0},
    "text": {"font": "simhei.ttf", "note_h": 135.0, "label_h": 100.0, "mark_h": 100.0, "spec_h": 130.0},
    "dim": {
        "tick": 30.0, "ext_offset": 30.0, "ext_beyond": 30.0, "text_gap": 20.0, "text_color": 6,
        "h_overall": 160.0, "h_detail": 130.0, "h_min": 80.0,
        "first_offset": 220.0, "row_gap": 230.0, "overall_min_offset": 460.0,
        "hole_spacing": "outside", "hole_row_tol": 30.0, "overall_w": "bottom", "overall_h": "left", "diagonals": True,
        # 喇叭孔沉头的锥角（度）：剖面示意上那一段斜面多长照它算；0 = 不标那一段（2026-12-12）
        "countersink_angle": 90.0,
        # 尺寸起止符号（`ARROWS`）；`tick` 是它的大小（斜划长 / 箭头长）
        "arrow": "oblique",
    },
    "leader": {"out": 60.0, "landing": 30.0, "dia_prefix": "φ", "radius_prefix": "R"},
    "arc": {"offset": 180.0},
    "notes": {
        "orientation": [], "below": 300.0,
        "label_a": "", "label_b": "", "mark_text": "", "mark_corner": "",
        "waterjet": "水切线", "finished": "成品图", "detail": "放大图", "inner": "室内", "outer": "室外",
        "frit": [], "align_edge": "", "blacken": "",
        # 圆弧玻璃（直加弯）：立面上弧长那一段前面的字、剖面的标题；两条直边垂直时另写的一句（空 = 不写）
        "arc_len": "弧长", "section_title": "1-1 剖面图", "square_legs": "",
        # 合片开喇叭孔沉头的剖面示意上，引到喇叭口的那一句（空 = 不写，2026-12-12）
        "countersink": "",
    },
    "layout": {"pair_gap": 0.8, "view_gap": 600.0, "detail_side": "left"},
    "opening": {"rect": "finished", "polygon": "finished"},
    "hatch": {"frit_angle": 45.0, "frit_step": 50.0, "slot_angle": 45.0, "slot_step": 6.0},
    # 图框与标题栏（2026-12-13 公共格式）：缺省不画；开着时按 GB/T 14689 的幅面挑比例，图框标题栏装成块
    "frame": {"on": False, "paper": "A4", "binding": True, "ref_scale": 1, "company": ""},
    # 五金开口的预设：{名字: {"family": 参数族, "params": {参数名: 毫米}}}。族与参数名在 `hardware.FAMILIES`
    "hardware": {},
}

#: 看着的大小（字高、间距、箭头、虚线一划多长……）：带图框时按出图比例一起缩放（`scaled`）。
#: 五金预设、角度、倍数、玻璃本身的尺寸都不在里面
LENGTHS = (
    "hidden.dash", "hidden.gap",
    "text.note_h", "text.label_h", "text.mark_h", "text.spec_h",
    "dim.tick", "dim.ext_offset", "dim.ext_beyond", "dim.text_gap", "dim.h_overall", "dim.h_detail", "dim.h_min",
    "dim.first_offset", "dim.row_gap", "dim.overall_min_offset",
    "arc.offset", "leader.out", "leader.landing", "notes.below", "layout.view_gap",
    "hatch.frit_step", "hatch.slot_step",
)


@dataclass(frozen=True)
class Field:
    """字段目录里的一格。`kind`：num / int / color / lw / text / choice / bool / lines / hardware。"""

    path: str
    label: str
    kind: str
    group: str
    lo: float = 0.0
    hi: float = 0.0
    choices: tuple = ()
    max_len: int = 40


_LINE_KINDS = (("glass", "玻璃线"), ("waterjet", "水切线"), ("dim", "标注线"), ("text", "文字"),
               ("hatch", "填充线"), ("detail", "放大图"), ("section", "示意图"), ("frame", "图框"))

#: 编辑器里的分组（先后就是左边那一列的先后）
GROUPS = ("线", "文字", "尺寸标注", "引线", "固定说明文字", "排版", "开口画法", "填充", "图框", "五金预设")


def _line_fields() -> list[Field]:
    out = []
    for key, zh in _LINE_KINDS:
        out.append(Field(f"lines.{key}.layer", f"{zh} 图层", "text", "线", max_len=30))
        out.append(Field(f"lines.{key}.color", f"{zh} 颜色", "color", "线", 1, 255))
        out.append(Field(f"lines.{key}.lw", f"{zh} 线宽", "lw", "线"))
    return out


FIELDS: tuple[Field, ...] = (
    Field("name", "标准名称", "text", "线", max_len=40),
    *_line_fields(),
    Field("hidden.dash", "虚线 一划长", "num", "线", 0.1, 500),
    Field("hidden.gap", "虚线 间隔", "num", "线", 0.1, 500),
    Field("dxf.lwdisplay", "屏幕上显示线宽", "bool", "线"),
    Field("text.font", "字体文件", "text", "文字", max_len=60),
    Field("text.note_h", "朝向说明 字高", "num", "文字", 0.5, 1000),
    Field("text.label_h", "片标签 字高", "num", "文字", 0.5, 1000),
    Field("text.mark_h", "标 字高", "num", "文字", 0.5, 1000),
    Field("text.spec_h", "规格文字 字高", "num", "文字", 0.5, 1000),
    Field("dim.arrow", "尺寸起止符号", "choice", "尺寸标注", choices=tuple(ARROWS.items())),
    Field("dim.tick", "起止符号大小", "num", "尺寸标注", 0.1, 300),
    Field("dim.ext_offset", "界线离被标点", "num", "尺寸标注", 0, 300),
    Field("dim.ext_beyond", "界线伸出尺寸线", "num", "尺寸标注", 0, 300),
    Field("dim.text_gap", "数字离尺寸线", "num", "尺寸标注", 0, 300),
    Field("dim.text_color", "数字颜色", "color", "尺寸标注", 1, 255),
    Field("dim.h_overall", "总尺寸 字高", "num", "尺寸标注", 0.5, 1000),
    Field("dim.h_detail", "细部尺寸 字高", "num", "尺寸标注", 0.5, 1000),
    Field("dim.h_min", "挤的时候最小字高", "num", "尺寸标注", 0.5, 1000),
    Field("dim.first_offset", "第一道离轮廓", "num", "尺寸标注", 1, 3000),
    Field("dim.row_gap", "每道间隔", "num", "尺寸标注", 1, 3000),
    Field("dim.overall_min_offset", "总尺寸至少离轮廓", "num", "尺寸标注", 1, 5000),
    Field("dim.hole_spacing", "孔距标在", "choice", "尺寸标注", choices=tuple(HOLE_SPACINGS.items())),
    Field("dim.hole_row_tol", "同一排孔的高差", "num", "尺寸标注", 0, 500),
    Field("dim.overall_w", "总宽标在", "choice", "尺寸标注", choices=tuple(SIDES_W.items())),
    Field("dim.overall_h", "总高标在", "choice", "尺寸标注", choices=tuple(SIDES_H.items())),
    Field("dim.diagonals", "异形标对角线", "bool", "尺寸标注"),
    Field("dim.countersink_angle", "沉头锥角（度）", "num", "尺寸标注", 0, 170),
    Field("arc.offset", "弧长标注离弧", "num", "尺寸标注", 1, 3000),
    Field("leader.out", "引线出头", "num", "引线", 0, 1000),
    Field("leader.landing", "引线落线长", "num", "引线", 0, 1000),
    Field("leader.dia_prefix", "直径前缀", "text", "引线", max_len=4),
    Field("leader.radius_prefix", "半径前缀", "text", "引线", max_len=4),
    Field("notes.orientation", "朝向说明", "lines", "固定说明文字", max_len=60),
    Field("notes.below", "朝向说明离底部标注", "num", "固定说明文字", 0, 3000),
    Field("notes.label_a", "A 片标签", "text", "固定说明文字", max_len=30),
    Field("notes.label_b", "B 片标签", "text", "固定说明文字", max_len=30),
    Field("notes.mark_text", "标 的字", "text", "固定说明文字", max_len=10),
    Field("notes.mark_corner", "标 写在", "choice", "固定说明文字", choices=tuple(CORNERS.items())),
    Field("notes.waterjet", "水切线 的字", "text", "固定说明文字", max_len=20),
    Field("notes.finished", "成品图 的字", "text", "固定说明文字", max_len=20),
    Field("notes.detail", "放大图 的字", "text", "固定说明文字", max_len=20),
    Field("notes.inner", "室内 的字", "text", "固定说明文字", max_len=20),
    Field("notes.outer", "室外 的字", "text", "固定说明文字", max_len=20),
    Field("notes.frit", "彩釉说明", "lines", "固定说明文字", max_len=60),
    Field("notes.align_edge", "合片对齐边 的字", "text", "固定说明文字", max_len=20),
    Field("notes.blacken", "涂黑 的字", "text", "固定说明文字", max_len=20),
    Field("notes.arc_len", "弧长 的字", "text", "固定说明文字", max_len=10),
    Field("notes.section_title", "剖面图 的标题", "text", "固定说明文字", max_len=20),
    Field("notes.square_legs", "两条直边垂直时写的一句", "text", "固定说明文字", max_len=30),
    Field("notes.countersink", "喇叭孔沉头 的字", "text", "固定说明文字", max_len=30),
    Field("layout.pair_gap", "两片间距（片宽的倍数）", "num", "排版", 0.1, 5),
    Field("layout.view_gap", "视图之间留空", "num", "排版", 1, 5000),
    Field("layout.detail_side", "放大图摆在", "choice", "排版", choices=tuple(DETAIL_SIDES.items())),
    Field("opening.rect", "矩形玻璃的开口画成", "choice", "开口画法", choices=tuple(OPENINGS.items())),
    Field("opening.polygon", "异形玻璃的开口画成", "choice", "开口画法", choices=tuple(OPENINGS.items())),
    Field("hatch.frit_angle", "彩釉填充 角度", "num", "填充", 0, 180),
    Field("hatch.frit_step", "彩釉填充 间距", "num", "填充", 0.1, 1000),
    Field("hatch.slot_angle", "卡槽填充 角度", "num", "填充", 0, 180),
    Field("hatch.slot_step", "卡槽填充 间距", "num", "填充", 0.05, 1000),
    Field("frame.on", "画图框和标题栏", "bool", "图框"),
    Field("frame.paper", "图纸幅面", "choice", "图框", choices=tuple(PAPERS.items())),
    Field("frame.binding", "留装订边", "bool", "图框"),
    Field("frame.ref_scale", "长度基准比例", "int", "图框", 1, 500),
    Field("frame.company", "单位名称", "text", "图框", max_len=40),
    Field("hardware", "五金预设", "hardware", "五金预设"),
)

_BY_PATH = {f.path: f for f in FIELDS}


def field(path: str) -> Field | None:
    return _BY_PATH.get(path)


# ---------------------------------------------------------------- 取值、合并

def get(d: dict, path: str, default=None):
    """按「a.b.c」取一格；路上断了回 `default`。"""
    cur = d
    for key in path.split("."):
        if not isinstance(cur, dict) or key not in cur:
            return default
        cur = cur[key]
    return cur


def put(d: dict, path: str, value) -> dict:
    """交回改了这一格的**新的一份**（不就地改）。"""
    out = copy.deepcopy(d)
    cur = out
    keys = path.split(".")
    for key in keys[:-1]:
        nxt = cur.get(key)
        if not isinstance(nxt, dict):
            nxt = {}
            cur[key] = nxt
        cur = nxt
    cur[keys[-1]] = value
    return out


def _overlay(base, over):
    if isinstance(base, dict) and isinstance(over, dict):
        out = {k: copy.deepcopy(v) for k, v in base.items()}
        for k, v in over.items():
            out[k] = _overlay(base.get(k), v) if k in base else copy.deepcopy(v)
        return out
    return copy.deepcopy(over if over is not None else base)


def scaled(d: dict | None, k: float) -> dict:
    """`LENGTHS` 那几格乘 `k`（并过基线的新的一份）。`k` 不是正数时原样交回。"""
    out = merged(d)
    if not (_is_num(k) and k > 0) or abs(float(k) - 1.0) < 1e-12:
        return out
    for path in LENGTHS:
        v = get(out, path)
        if _is_num(v):
            out = put(out, path, float(v) * float(k))
    return out


def merged(d: dict | None) -> dict:
    """基线 ← 这一份（这一份里有的照它，没有的照基线；不认识的键原样留着）。交回新的一份。"""
    out = _overlay(BASELINE, d if isinstance(d, dict) else {})
    out["schema"] = SCHEMA
    return out


# ---------------------------------------------------------------- 校验

def _is_num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and abs(v) != float("inf")


def _check(f: Field, v) -> str:
    """一格的问题（人话）；没问题回空串。"""
    if f.kind in ("num", "int"):
        if not _is_num(v):
            return f"{f.label}要是一个数"
        if not (f.lo <= float(v) <= f.hi):
            return f"{f.label}要在 {_fmt(f.lo)} 到 {_fmt(f.hi)} 之间"
        return ""
    if f.kind == "color":
        if not isinstance(v, int) or isinstance(v, bool) or not (1 <= v <= 255):
            return f"{f.label}要是 1 到 255 的色号"
        return ""
    if f.kind == "lw":
        if v not in LINEWEIGHTS:
            return f"{f.label}只能是这几档：" + "、".join(_lw_zh(x) for x in LINEWEIGHTS)
        return ""
    if f.kind == "bool":
        return "" if isinstance(v, bool) else f"{f.label}只能是是或否"
    if f.kind == "choice":
        keys = [k for k, _zh in f.choices]
        return "" if v in keys else f"{f.label}只能是：" + "、".join(zh for _k, zh in f.choices)
    if f.kind == "text":
        if not isinstance(v, str) or "\n" in v or len(v) > f.max_len:
            return f"{f.label}要是一行字，最多 {f.max_len} 个字"
        return ""
    if f.kind == "lines":
        if not isinstance(v, list) or len(v) > 30:
            return f"{f.label}要是几行字（最多 30 行）"
        for row in v:
            parts = row if isinstance(row, list) else [row]
            if not parts or len(parts) > 4 or not all(isinstance(s, str) and s.strip() and "\n" not in s
                                                      and len(s) <= f.max_len for s in parts):
                return f"{f.label}的每一条要是一行字（分几行写的最多 4 行，每行最多 {f.max_len} 个字）"
        return ""
    if f.kind == "hardware":
        from bll.dwg.draw import hardware

        return hardware.presets_problem(v)
    return ""


def _fmt(v) -> str:
    return str(int(v)) if float(v) == int(v) else str(v)


def _lw_zh(lw: int) -> str:
    return f"{lw / 100:.2f}"


def problems(d: dict | None) -> list[str]:
    """这一份标准的问题清单（人话，一条一句不带句号）；空 = 能存、能用。"""
    if not isinstance(d, dict):
        return ["标准要是一份结构化的数据"]
    m = merged(d)
    out: list[str] = []
    for f in FIELDS:
        why = _check(f, get(m, f.path))
        if why:
            out.append(why)
    if _is_num(get(m, "dim.h_min")) and _is_num(get(m, "dim.h_detail")) and get(m, "dim.h_min") > get(m, "dim.h_detail"):
        out.append("挤的时候最小字高不能比细部尺寸的字高还大")
    if str(get(m, "dxf.version") or "").upper() not in ("R2000", "R2004", "R2007", "R2010", "R2013", "R2018"):
        out.append("DXF 版本只能是 R2000、R2004、R2007、R2010、R2013、R2018")
    return out


def lacks(d: dict, needs) -> list[str]:
    """画这张图要用到、而这一份标准里空着的东西（人话）。`needs` 是引擎报上来的键：
    `hardware:<预设名>`、`notes.<键>`。"""
    m = merged(d)
    out: list[str] = []
    for need in needs or ():
        need = str(need)
        if need.startswith("hardware:"):
            name = need.split(":", 1)[1]
            if name not in (m.get("hardware") or {}):
                out.append(f"五金预设里没有「{name}」")
        elif not get(m, need):
            f = field(need)
            out.append(f"「{f.label if f else need}」还空着")
    return out


# ---------------------------------------------------------------- 文件、指纹

def dumps(d: dict) -> str:
    """导出成文本（JSON，中文不转义、键的先后照基线）。"""
    return json.dumps(merged(d), ensure_ascii=False, indent=2)


def loads(text: str) -> tuple[dict | None, list[str]]:
    """从文件里的字读一份标准：JSON，或者 YAML。返回 (标准, 问题清单)；读不出来标准是 None。"""
    raw = (text or "").lstrip("﻿").strip()
    if not raw:
        return None, ["文件是空的"]
    obj = None
    try:
        obj = json.loads(raw)
    except ValueError:
        try:
            import yaml

            obj = yaml.safe_load(raw)
        except Exception:  # noqa: BLE001 - 两种都读不出：下面说人话
            obj = None
    if not isinstance(obj, dict):
        return None, ["这份文件读不成绘图标准（要 JSON 或 YAML）"]
    if isinstance(obj.get("standard"), dict):        # 包了一层的也收
        obj = obj["standard"]
    bad = problems(obj)
    return merged(obj), bad


def fingerprint(d: dict) -> str:
    """内容指纹（12 位）：规范成同一种写法再算，键的先后、空白不影响。"""
    canon = json.dumps(merged(d), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha1(canon.encode("utf-8")).hexdigest()[:12]


# ---------------------------------------------------------------- 给引擎的只读小接口

class Std:
    """一份合并过基线的标准，给绘制引擎取值用（`std.n("dim.tick")`、`std.s("notes.waterjet")`）。"""

    def __init__(self, d: dict | None):
        self.d = merged(d)

    def get(self, path: str, default=None):
        return get(self.d, path, default)

    def n(self, path: str) -> float:
        v = get(self.d, path)
        if not _is_num(v):
            v = get(BASELINE, path, 0.0)
        return float(v)

    def s(self, path: str) -> str:
        return str(get(self.d, path) or "")

    def line(self, kind: str) -> dict:
        """这一类线的 dxfattribs（层、颜色、线宽）。"""
        row = get(self.d, f"lines.{kind}") or get(BASELINE, f"lines.{kind}")
        return {"layer": str(row.get("layer") or kind), "color": int(row.get("color") or 7),
                "lineweight": int(row.get("lw") or 13)}

    def hardware(self, name: str) -> dict | None:
        row = (self.d.get("hardware") or {}).get(name)
        return row if isinstance(row, dict) else None
