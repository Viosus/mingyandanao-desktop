# -*- coding: utf-8 -*-
"""编号对照图：程序在图纸上认出的每一片玻璃、每个孔、每个门夹、每块立面玻璃，在图上画一个编号圈（2026-10-21）。

来历
----
用户让看了黑湖科技（blacklake.cn）的质检 Agent，它的「质检气泡图」在图纸上给每一项打编号气泡，旁边清单的行号
与气泡一一对应——「点选编号，图纸与清单同步定位」「图上哪一处，表里哪一项」。我们这边孔数、门夹数
（`features.py`，2026-10-20 电动门那一单）、每张小图上的玻璃片（`pieces.py` / `sheets.py`）、立面图玻璃块
（`elevation.py`）都是**程序数出来的**，结果却只写在 Excel 里，人要核数只能自己翻图（电动门那单的「数孔」
就卡在这里）。用户拍板「可以全做」：出这几种清单时另出一份图纸 PDF，在程序认出的每一处画编号圈，
编号与清单里那一行的编号一模一样，人对着清单扫一眼图就知道程序数得对不对。

口径（别退回去）
----------------
- **编号即连接键**：清单（Excel）里「图上编号」那一列与 PDF 上的圈逐个对应。编号怎么写只此一处（`label`），
  几张清单与 PDF 都从同一份 `Plan` 取——别在清单那边按行号另算一遍（本仓吃过「两处各写一份判据」的亏）。
  玻璃是「1」「2」…，孔是「孔1」，门夹是「夹1」，立面图上的待确认是「待1」。
- **PDF 书签就是清单**：每一处一条书签（「3. BL-414」「孔 7（BL-02 上）」），点书签跳到那一页、
  定位到那个圈附近（`bookmarkPage` 带 FitR）；任何 PDF 阅读器里「点一行就定位到图上那一处」都成立，不另写查看器。
- **只画、不判**：位置用各模块已经算好的坐标（轮廓包围盒中心 / 孔圆心 / 门夹那组圆弧的中心 / 块内矩形中心 /
  立面玻璃块中心），不读尺寸、不改一个数。图纸坐标换到纸面只走 `to_pdf.PageFit.to_paper`（画图纸那边同一份）。
- **一个都没认出来就不出**（不出一张空图）；画不出来（没有 CAD 通道、DWG 转不出、超上限）照旧只出 Excel，
  原因接在那条出口原有的结果句后面，只说原因（铁律 12）。画成了清单才写「图上编号」那一列——列里写着编号、
  图却没出，人就会去找一张不存在的图。
- 圈是画出来的界面元素（铁律 5 只管文字）：红色细线、半透明白底，底下的尺寸字照样看得见；圈里的编号是真文字
  （能搜、能读回）。挤在一起的几处圈跟着缩小，最小 `_R_MIN` 点。
- 产物名 = 清单的文件名 + 「_编号对照.pdf」，放在清单旁边（`companion_path`）；登记成 `converted`
  （同转格式产物，**不用 export**——交付阶段数的是 export）。

零 Qt、不联网；读库只在登记产物那一下（调用方给了 conn 才登记）。
"""
from __future__ import annotations

import logging
import math
import shutil
import tempfile
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from bll import errtext
from bll.dwg.geom import dwg_params

log = logging.getLogger(__name__)

_DEFAULTS: dict = {
    # 出不出编号对照图
    "enabled": True,
    # 一份最多标多少处：超了不出（几千个圈挤在图上看不清，不如不画），只说原因
    "max_marks": 3000,
}

#: 四种标记，书签分组也按这个顺序
KINDS = ("glass", "hole", "clamp", "pending")
_PREFIX = {"glass": "", "hole": "孔", "clamp": "夹", "pending": "待"}
_GROUP_ZH = {"glass": "玻璃", "hole": "孔", "clamp": "门夹", "pending": "待确认"}
_UNIT_ZH = {"glass": "处", "hole": "个", "clamp": "个", "pending": "处"}

#: 产物名的尾巴
SUFFIX = "_编号对照"

#: 圈的半径（点）、挤在一起时最小缩到多少、白底的透明度、线宽、颜色
_R = 6.0
_R_MIN = 2.8
_FILL_ALPHA = 0.72
_LINE_W = 0.6
_INK = (0.85, 0.1, 0.1)
#: 书签定位：圈周围这么大一块（点）放进阅读器窗口里
_VIEW_PAD = 72.0


def load_params(overrides: dict | None = None) -> dict:
    """`config/dwg.yaml` 的 `bubbles` 段（代码层同缺省：升级机器读不到新增配置段那个坑）。"""
    return dwg_params("bubbles", _DEFAULTS, overrides)


def label(kind: str, n: int) -> str:
    """第 n 个这种标记的编号：玻璃「3」、孔「孔7」、门夹「夹2」、待确认「待1」。**编号规则只此一处**。"""
    return f"{_PREFIX.get(kind, '')}{int(n)}"


@dataclass
class Mark:
    """图上的一处标记。坐标是 `space` 那个布局里的图纸坐标（Model 是 WCS）。"""

    kind: str
    n: int
    space: str
    x: float
    y: float
    #: 书签里编号后面那一截：玻璃是编号（「BL-414」「BL-105（第 2 / 8 处）」），孔与门夹是「BL-02 上」
    name: str = ""
    #: 第几份图纸（几份图一起时；从 0 数）
    src: int = 0
    #: 只画在这一组的页上（立面图统计一个立面一页，`Plan.pages`）；空 = 落在哪页画哪页
    group: str = ""

    @property
    def label(self) -> str:
        return label(self.kind, self.n)

    @property
    def bookmark(self) -> str:
        """书签上的那一句：「3. BL-414」「孔 7（BL-02 上）」「待 1（东立面 玻璃区…）」。"""
        if self.kind == "glass":
            return f"{self.n}. {self.name}" if self.name else str(self.n)
        head = f"{_PREFIX.get(self.kind, '')} {self.n}"
        return f"{head}（{self.name}）" if self.name else head


@dataclass
class Plan:
    """一份编号对照图要画的全部标记 + 清单那几列要写的编号（按清单那一行的对象认）。"""

    marks: list[Mark] = field(default_factory=list)
    #: id(清单那一行对应的对象) → 图上编号（玻璃 / 待确认那一行）
    labels: dict[int, str] = field(default_factory=dict)
    #: id(Figure) → 这一片上孔 / 门夹的编号（「孔1」「孔2」…）
    hole_labels: dict[int, list[str]] = field(default_factory=dict)
    clamp_labels: dict[int, list[str]] = field(default_factory=dict)
    #: 自己定的页（立面图统计：一个立面一页）：{第几份图纸: [(页名, 布局名, 裁切矩形, 组)]}。
    #: 没给的那几份照图纸 → PDF 那条的分页（图框 / 视口 / 布局 / 整张）
    pages: dict[int, list[tuple[str, str, tuple, str]]] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return bool(self.marks)

    def label_of(self, obj) -> str:
        return self.labels.get(id(obj), "")

    def _add(self, kind: str, n: int, points, name: str, src: int, group: str = "") -> None:
        pts = [(str(s), float(x), float(y)) for s, x, y in points]
        for k, (space, x, y) in enumerate(pts, start=1):
            shown = name
            if kind in ("glass", "pending") and len(pts) > 1:
                shown = f"{name}（第 {k} / {len(pts)} 处）" if name else f"第 {k} / {len(pts)} 处"
            self.marks.append(Mark(kind, n, space, x, y, shown, src, group))


def _reading_order(pts):
    """从上往下、从左往右（孔与门夹的编号按人看图的顺序排）。"""
    return sorted(pts, key=lambda p: (-round(float(p[1]), 3), round(float(p[0]), 3)))


def _glass_name(no: str, n: int) -> str:
    return no or f"第 {n} 号玻璃（没有编号）"


def worth_marking(fig) -> bool:
    """`features` 认出的一个轮廓值不值得标：有编号、或上面数出了孔 / 门夹。

    没编号也没孔没夹的闭合矩形多半是图框、表格框（画出来的 A4 图框就在 100～20000 那个范围里），
    标成「第 N 号玻璃」就是替图编了一片玻璃。图纸清单「孔与门夹」那张表也按这一条挑行。
    """
    if getattr(fig, "glass_no", "") or getattr(fig, "holes", 0) or getattr(fig, "clamps", 0):
        return True
    # 2026-11-16：没写编号、可图上给它标了半径 / 直径 / 弧长的，或认出是圆、椭圆的（有标注或编号作凭据才认成一片）也值得标
    return bool(getattr(fig, "curve_dims", None)) or str(getattr(fig, "kind", "") or "") in ("圆形", "椭圆形")


# ---------------------------------------------------------------- 三种清单 → Plan

def _add_features(plan: Plan, groups) -> None:
    """孔与门夹：按清单「孔与门夹」那张表的行序（每份图纸的 `figures` 顺序）连号。"""
    holes = clamps = 0
    for src, figs in groups:
        for f in figs:
            glass = plan.labels.get(id(f), "")
            on = f"{f.glass_no} 上" if f.glass_no else (f"第 {glass} 号玻璃上" if glass else "")
            hl: list[str] = []
            for x, y in _reading_order(getattr(f, "hole_points", []) or []):
                holes += 1
                plan.marks.append(Mark("hole", holes, f.space, float(x), float(y), on, src))
                hl.append(label("hole", holes))
            cl: list[str] = []
            for x, y in _reading_order(getattr(f, "clamp_points", []) or []):
                clamps += 1
                plan.marks.append(Mark("clamp", clamps, f.space, float(x), float(y), on, src))
                cl.append(label("clamp", clamps))
            plan.hole_labels[id(f)] = hl
            plan.clamp_labels[id(f)] = cl


def for_sheet_list(reads) -> Plan:
    """图纸清单（`drawing_sheets`）：玻璃清单的每一行（块 / 轮廓 / 只有编号 / 表格）+ 孔与门夹那张表。

    `reads` 是每份图纸的 `DrawingRead`（下标就是 `Mark.src`）。玻璃按「玻璃清单」的行序连号（每份图纸先 `pieces`
    再 `labels_only`，同 `drawing_sheets._glass_rows`）；同一份图纸上按编号对得上的轮廓（`features`）跟着那一行的号，
    圈画在轮廓中心、不再画在块 / 文字那儿（一片画两个圈就是两片）；对不上的轮廓接着往下编号。
    """
    from bll.dwg.features import norm_no

    plan = Plan()
    n = 0
    feature_groups = []
    for src, read in enumerate(reads):
        px = getattr(read, "pieces", None)
        fx = getattr(read, "features", None)
        figs = [f for f in (getattr(fx, "figures", None) or []) if worth_marking(f)]
        by_no: dict[str, list] = defaultdict(list)
        for f in figs:
            if f.glass_no:
                by_no[norm_no(f.glass_no)].append(f)
        taken: set[int] = set()
        rows = (list(px.pieces) + list(px.labels_only)) if px is not None else []
        for p in rows:
            matched = [f for f in by_no.get(norm_no(p.glass_no), []) if id(f) not in taken] if p.glass_no else []
            points = ([(f.space, *f.center) for f in matched] if matched
                      else list(getattr(p, "marks", []) or []))
            if not points:
                continue                     # 图上找不到它在哪：这一行不编号（清单上写着号而图上没有圈，比空着糟）
            n += 1
            plan.labels[id(p)] = label("glass", n)
            for f in matched:
                plan.labels[id(f)] = label("glass", n)
                taken.add(id(f))
            plan._add("glass", n, points, _glass_name(p.glass_no, n), src)  # noqa: SLF001
        for f in figs:
            if id(f) in taken:
                continue
            n += 1
            plan.labels[id(f)] = label("glass", n)
            plan._add("glass", n, [(f.space, *f.center)], _glass_name(f.glass_no, n), src)  # noqa: SLF001
        feature_groups.append((src, figs))
    _add_features(plan, feature_groups)
    return plan


def for_figures(groups) -> Plan:
    """图纸来的合同 / 订单（`ai_form._apply_drawing_features` 那一带）：每一片轮廓一个号，孔与门夹各自连号。

    `groups` = [(src, figures)]。合同模板是要签字的版式，不往里加列——这一份的清单就是 PDF 的书签
    （「1. py-7A（3孔2夹）」「孔 3（py-7A 上）」），合同里那一行的编号（「py-7A/3孔2夹/图4」）照书签对。
    """
    plan = Plan()
    n = 0
    groups = [(src, [f for f in (figs or []) if worth_marking(f)]) for src, figs in groups]
    for src, figs in groups:
        for f in figs:
            n += 1
            plan.labels[id(f)] = label("glass", n)
            name = _glass_name(f.glass_no, n)
            bits = [b for b in (getattr(f, "feature_tag", ""), f"{f.qty}块" if f.qty else "") if b]
            if bits:
                name += "（" + "，".join(bits) + "）"
            plan._add("glass", n, [(f.space, *f.center)], name, src)  # noqa: SLF001
    _add_features(plan, groups)
    return plan


#: 立面图统计一个立面一页时，立面四周多留这么多（立面外接框长边的比例）：尺寸链与图名在立面外头
_ELEV_PAD = 0.15


def for_takeoff(rows, pending, srcs, elevations=()) -> Plan:
    """玻璃尺寸统计（`glass_takeoff`）：玻璃明细的每一行（并完之后的，圈里是那一行的序号）+ 待确认的每一处。

    `rows` 是表上那几行（`glass_takeoff._merged_with_serials` 交回的那一份，**序号就是它们的先后**），
    `srcs` 是几份图纸的路径（`TakeoffRow.src` 按它找下标）。给了 `elevations`（`ElevationInfo`）就**一个立面一页**
    （裁到立面外接框四周多留 `_ELEV_PAD`，页名是图号 + 立面名），圈只画在它自己那个立面的页上——
    整张立面图挤在一页 A4 上，十个立面的圈全挤成一团；隔壁立面裁进来的那一截也不再画一遍（画两遍就是数两遍）。
    """
    plan = Plan()
    where = {str(p): i for i, p in enumerate(srcs)}
    for n, r in enumerate(rows, start=1):
        points = list(getattr(r, "marks", []) or [])
        if not points:
            continue                         # 图上找不到它在哪：不编号（序号照旧是 n，号与序号一致）
        plan.labels[id(r)] = label("glass", n)
        plan._add("glass", n, points, f"{r.elevation} {r.part}".strip(),  # noqa: SLF001
                  where.get(str(getattr(r, "src", "")), 0), f"E{getattr(r, 'elev', '')}")
    k = 0
    for p in pending:
        points = list(getattr(p, "marks", []) or [])
        if not points:
            continue
        k += 1
        plan.labels[id(p)] = label("pending", k)
        plan._add("pending", k, points, f"{p.elevation} {p.region}".strip(),  # noqa: SLF001
                  where.get(str(getattr(p, "src", "")), 0), f"E{getattr(p, 'elev', '')}")
    for e in elevations or ():
        group = f"E{e.idx}"
        mine = [m for m in plan.marks if m.group == group]
        if not mine:
            continue
        x0, y0, x1, y1 = e.box
        pad = _ELEV_PAD * max(x1 - x0, y1 - y0, 1.0)
        title = f"{e.sheet_no} {e.name}".strip() if getattr(e, "sheet_no", "") else e.name
        plan.pages.setdefault(mine[0].src, []).append(
            (title, mine[0].space, (x0 - pad, y0 - pad, x1 + pad, y1 + pad), group))
    if not plan.pages:
        for m in plan.marks:
            m.group = ""                     # 没按立面分页：落在哪页画哪页
    return plan


# ---------------------------------------------------------------- 画

def companion_path(product) -> Path:
    """清单旁边那份编号对照图的路径：清单名 + 「_编号对照.pdf」。"""
    p = Path(str(product))
    return p.with_name(f"{p.stem}{SUFFIX}.pdf")


def companion_of(product) -> str:
    """这份产物旁边有没有编号对照图（整理页「转出来的文件」那一栏跟着摆一行）。没有回空串。"""
    if not product:
        return ""
    p = Path(str(product))
    if p.stem.endswith(SUFFIX):
        return ""
    c = companion_path(p)
    return str(c) if c.is_file() else ""


def _space_name(space) -> str:
    try:
        return str(space.name)
    except Exception:  # noqa: BLE001
        return "Model"


def _viewports(space) -> list:
    """图纸空间布局上的视口：[(模型 → 纸面的矩阵, 视口在纸面上的矩形)]。只认正视（俯视）的、id 不是 1 的。"""
    out = []
    try:
        vps = list(space.query("VIEWPORT"))
    except Exception:  # noqa: BLE001
        return out
    for vp in vps:
        try:
            if int(vp.dxf.get("id", 0) or 0) == 1 or not vp.is_top_view or vp.get_scale() <= 0:
                continue
            c = vp.dxf.center
            w, h = abs(float(vp.dxf.width)), abs(float(vp.dxf.height))
            if w <= 0 or h <= 0:
                continue
            out.append((vp.get_transformation_matrix(),
                        (float(c[0]) - w / 2, float(c[1]) - h / 2, float(c[0]) + w / 2, float(c[1]) + h / 2)))
        except Exception:  # noqa: BLE001 - 畸形视口跳过
            continue
    return out


def _inside(rect, x: float, y: float) -> bool:
    from bll.dwg.sheets import _contains

    return _contains(rect, x, y)


def _where_on(space, rect, marks: list, vports: list, group: str = "") -> list:
    """这一页上有哪几处：[(标记, 这一页那片空间里的 x, y)]。同一个布局的直接比；模型空间的标记经视口换到图纸空间。
    页有组（一个立面一页）时只认这一组的标记。"""
    name = _space_name(space)
    got = []
    for m in marks:
        if group and m.group != group:
            continue
        pt = None
        if m.space == name:
            pt = (m.x, m.y)
        elif m.space == "Model" and name != "Model":
            for mat, box in vports:
                try:
                    q = mat.transform((m.x, m.y, 0.0))
                except Exception:  # noqa: BLE001
                    continue
                if _inside(box, float(q[0]), float(q[1])):
                    pt = (float(q[0]), float(q[1]))
                    break
        if pt is None:
            continue
        if rect is not None and not _inside(rect, pt[0], pt[1]):
            continue
        got.append((m, pt[0], pt[1]))
    return got


def _space_of(doc, name: str):
    try:
        return doc.modelspace() if name == "Model" else doc.layouts.get(name)
    except Exception:  # noqa: BLE001
        return None


def _page_plan(doc, src_path: Path, marks: list, index=None, own=None) -> tuple[str, list]:
    """定页：照图纸 → PDF 那条的分页（`to_pdf._pages_of`），哪一页上有哪几处；哪一页都落不进的，按它所在的布局整张补一页。

    按图框 / 视口切出来的页全留着（页序 = 清单「每张小图」的序号）；别的分法只留有标记的页。
    `own` = `Plan.pages` 里这一份图纸自己定的页（[(页名, 布局名, 矩形, 组)]），给了就不照图纸 → PDF 那条分页。
    """
    from bll.dwg import to_pdf as T

    if own:
        used = "own"
        pages = [(title, sp, rect, group) for title, name, rect, group in own
                 if (sp := _space_of(doc, name)) is not None]
    else:
        used, got = T._pages_of(doc, src_path, "auto", index=index)  # noqa: SLF001
        pages = [(title, space, rect, "") for title, space, rect in got]
    plan: list = []
    placed: set[int] = set()
    vcache: dict[int, list] = {}
    for title, space, rect, group in pages:
        key = id(space)
        if key not in vcache:
            vcache[key] = _viewports(space) if _space_name(space) != "Model" else []
        on = _where_on(space, rect, marks, vcache[key], group)
        placed.update(id(m) for m, _x, _y in on)
        plan.append([title, space, rect, on])
    left = [m for m in marks if id(m) not in placed]
    for name in dict.fromkeys(m.space for m in left):
        space = _space_of(doc, name)
        if space is None:
            continue
        on = [(m, m.x, m.y) for m in left if m.space == name]
        plan.append(["整张图" if name == "Model" else f"整张图（{name}）", space, None, on])
    if used != "sheet":
        plan = [pg for pg in plan if pg[3]]
    return used, plan


def _radii(on: list, fit) -> list[float]:
    """每个圈的半径：离最近的那个圈不到两个半径就跟着缩，最小 `_R_MIN`。"""
    pts = [fit.to_paper(x, y) for _m, x, y in on]
    out = []
    for i, (x, y) in enumerate(pts):
        near = min((math.hypot(x - a, y - b) for j, (a, b) in enumerate(pts) if j != i), default=10 * _R)
        out.append(max(_R_MIN, min(_R, 0.48 * near)))
    return out


#: 玻璃 / 待确认的圈往上抬：圈的中心在那一处正上方这么多个半径，底下留一个小点、一根短线指着那一处
#: ——一片玻璃的正中间往往就写着它的编号（「py-7A」），圈压在正中间就把图上那个编号盖住了，
#: 而对清单时人要看的正是「圈里的号 ↔ 图上写的编号」。孔与门夹的圈照旧压在那一处正中（那一处就是要标的东西）
_LIFT = 1.8
_DOT_R = 0.9


def bubble_center(kind: str, px: float, py: float, r: float) -> tuple[float, float]:
    """这一处（纸面 px, py）的圈画在哪：孔 / 门夹就在那一处，玻璃 / 待确认往正上方抬 `_LIFT` 个半径。"""
    if kind in ("glass", "pending"):
        return px, py + _LIFT * r
    return px, py


def _draw_marks(c, font: str, on: list, fit) -> list[tuple[Mark, float, float, float]]:
    """在这一页上画圈：先画全部的圈、再写全部的编号（字压在圈上面）。返回 [(标记, 那一处的纸面 x, y, 半径)]。"""
    from reportlab.pdfbase.pdfmetrics import stringWidth

    radii = _radii(on, fit)
    drawn = []
    for (m, x, y), r in zip(on, radii):
        px, py = fit.to_paper(x, y)
        size = r
        w = stringWidth(m.label, font, size)
        if w > 1.6 * r:
            r = w / 1.6                       # 字多的编号（「孔123」）把圈撑大，字不缩
        cx, cy = bubble_center(m.kind, px, py, r)
        drawn.append((m, px, py, cx, cy, r, size))
    c.saveState()
    c.setLineWidth(_LINE_W)
    c.setStrokeColorRGB(*_INK)
    for _m, px, py, cx, cy, r, _s in drawn:
        if (cx, cy) != (px, py):              # 抬起来的圈：一根短线连到那一处
            c.line(px, py, cx, cy - r)
    c.setFillColorRGB(1, 1, 1)
    try:
        c.setFillAlpha(_FILL_ALPHA)
    except Exception:  # noqa: BLE001 - 老 reportlab 没有透明度：白底照画
        pass
    for _m, _px, _py, cx, cy, r, _s in drawn:
        c.circle(cx, cy, r, stroke=1, fill=1)
    try:
        c.setFillAlpha(1.0)
    except Exception:  # noqa: BLE001
        pass
    c.setFillColorRGB(*_INK)
    for m, px, py, cx, cy, _r, size in drawn:
        if (cx, cy) != (px, py):
            c.circle(px, py, _DOT_R, stroke=0, fill=1)
        c.setFont(font, size)
        c.drawCentredString(cx, cy - size * 0.36, m.label)
    c.restoreState()
    return [(m, px, py, r) for m, px, py, _cx, _cy, r, _s in drawn]


def render(sources, plan: Plan, out_path, *, docs=None, names=None, indexes=None,
           should_stop=None, progress=None):
    """按 `plan` 出编号对照图。返回 `to_pdf.RenderResult`；`ok=False` 时 `note` 是中文原因（一个标记都没有时 note 是空串）。

    `sources` 是每份图纸的路径（`Mark.src` 是下标）；`docs` 给了就用调用方已经读好的 ezdxf 文档（省一次解析，
    **会改这份内存副本**：换中文字体、去白色遮罩，同 `to_pdf`）；`indexes` 是每份图纸已经切好的 `SheetIndex`（省一次切图）。
    画布只在最后 `save` 那一下落盘：停下来、或哪一步没成，一个字节都没写。
    """
    from bll.dwg import to_pdf as T

    out = T.RenderResult(mode="auto")
    marks = list(plan.marks)
    if not marks:
        return out
    params = load_params()
    if not params["enabled"]:
        return out
    if len(marks) > int(params["max_marks"]):
        out.note = (f"图上要标 {len(marks)} 处，超过上限 {int(params['max_marks'])}"
                    "（config/dwg.yaml 里 bubbles 段的 max_marks），没有出。")
        return out
    try:
        import reportlab.pdfgen.canvas  # noqa: F401

        from bll.formats.pdf_cn import register_cjk_font
    except ImportError:
        out.note = T._NO_REPORTLAB  # noqa: SLF001
        return out
    font, why = register_cjk_font()
    if not font:
        out.note = why
        return out
    try:
        return _render(sources, marks, Path(str(out_path)), out, font, docs=docs, names=names,
                       plan_pages=plan.pages,
                       indexes=indexes, should_stop=should_stop, progress=progress)
    except T._Stopped:  # noqa: SLF001
        out.path, out.ok, out.stopped, out.pages = "", False, True, 0
        out.note = T.STOPPED_NOTE
        return out


def _render(sources, marks: list, target: Path, out, font: str, *, docs, names, indexes, plan_pages,
            should_stop, progress):
    from reportlab.pdfgen import canvas as _canvas

    from bll.dwg import to_pdf as T

    paths = [Path(str(s)) for s in sources]
    shown = [str(names[i]) if names and i < len(names) and names[i] else p.name for i, p in enumerate(paths)]
    srcs = sorted({m.src for m in marks if 0 <= m.src < len(paths)})
    own_pages = plan_pages or {}
    max_pages = T._limit("max_pages", 200)  # noqa: SLF001
    order = {id(m): i for i, m in enumerate(marks)}

    # 先把每份图纸读好、定好页（超页数要在画之前就知道，不画一半）
    prepared = []
    total_pages = 0
    for src in srcs:
        p = paths[src]
        mine = [m for m in marks if m.src == src]
        say = T._prefixed(progress, f"第 {src + 1} / {len(paths)} 份「{shown[src]}」：") if len(srcs) > 1 \
            else progress  # noqa: SLF001
        T._say(say, "正在读图……")  # noqa: SLF001
        doc = docs[src] if docs and src < len(docs) and docs[src] is not None else None
        if doc is None:
            doc, why = T._open(p, should_stop)  # noqa: SLF001
            if T._stop_requested(should_stop):  # noqa: SLF001
                raise T._Stopped()  # noqa: SLF001
            if doc is None:
                out.note = why if len(srcs) == 1 else f"「{shown[src]}」画不出来：{why}"
                return out
            if why.startswith("NOTE:"):
                out.flags.append(why[len("NOTE:"):])
        if not T._use_cjk_fonts(doc):  # noqa: SLF001
            from bll import fonts

            out.flags.append(fonts.no_cjk_font_said())
        T._drop_wipeouts(doc)  # noqa: SLF001
        index = indexes[src] if indexes and src < len(indexes) else None
        used, pages = _page_plan(doc, p, mine, index=index, own=own_pages.get(src))
        if not pages:
            out.note = "图上标的那几处一页都落不进。"
            return out
        total_pages += len(pages)
        if total_pages > max_pages:
            out.note = (f"编号对照图要出 {total_pages} 页以上，超过上限 {max_pages} 页"
                        "（config/dwg.yaml 里 render 段的 max_pages），没有出。")
            return out
        prepared.append((src, doc, pages, say))

    target.parent.mkdir(parents=True, exist_ok=True)
    c = _canvas.Canvas(str(target))
    try:
        c.setTitle(f"{shown[srcs[0]]}{SUFFIX}" if len(srcs) == 1 else f"{shown[srcs[0]]}等 {len(srcs)} 份{SUFFIX}")
    except Exception:  # noqa: BLE001 - 元数据写不进去不影响出图
        pass

    groups: set[str] = set()             # 已经挂过锚的分组书签（锚在这一组第一个画出来的圈上）
    anchored: set[int] = set()           # 已经挂过书签锚的标记（一处画在几页上时，锚在第一页）
    page_keys: dict[int, list[tuple[str, str]]] = defaultdict(list)
    drawn_total = 0
    for src, doc, pages, say in prepared:
        recorded: dict[int, object] = {}
        for n_page, (title, space, rect, on) in enumerate(pages, start=1):
            if T._stop_requested(should_stop):  # noqa: SLF001
                raise T._Stopped()  # noqa: SLF001
            T._say(say, f"正在画编号对照图：第 {n_page} / {len(pages)} 页……")  # noqa: SLF001
            key = id(space)
            if key not in recorded:
                recorded[key] = T._record(doc, space, should_stop)[0]  # noqa: SLF001
            n, fit = T.draw_page(c, recorded[key], rect)
            drawn_total += n
            if fit is None and on:
                fit = _fit_marks(on)
                c.setPageSize((fit.width, fit.height))
            mark_key = f"p{src}-{n_page}"
            c.bookmarkPage(mark_key)
            if n_page == 1:
                c.bookmarkPage(f"f{src}")       # 几份图纸一起时第一层书签：这一份的第一页
                c.bookmarkPage(f"pg{src}")      # 「页」那一组
            page_keys[src].append((mark_key, f"{n_page}. {title}"))
            if fit is not None and on:
                for m, px, py, r in _draw_marks(c, font, on, fit):
                    idx = order[id(m)]
                    if idx in anchored:
                        continue
                    anchored.add(idx)
                    pad = max(_VIEW_PAD, 4 * r)
                    view = dict(fit="FitR", left=px - pad, bottom=py - pad, right=px + pad, top=py + pad)
                    c.bookmarkPage(f"b{idx}", **view)
                    gkey = f"g{m.src}-{m.kind}"
                    if gkey not in groups:
                        groups.add(gkey)
                        c.bookmarkPage(gkey, **view)
            c.showPage()
        out.titles += [t for _k, t in page_keys[src]]
    if not drawn_total:
        out.note = T._NOTHING_DRAWN  # noqa: SLF001
        return out
    _outline(c, marks, anchored, srcs, shown, page_keys)
    if T._stop_requested(should_stop):  # noqa: SLF001
        raise T._Stopped()  # noqa: SLF001
    try:
        c.save()
    except Exception as exc:  # noqa: BLE001
        log.warning("编号对照图存不下：%s：%r", target, exc)
        out.note = f"PDF 写不进 {target.name}（{errtext.said(exc)}）。"
        return out
    missing = len(marks) - len(anchored)
    if missing:
        out.flags.append(f"有 {missing} 处在图上找不到它所在的那一页，没画")
    out.path, out.ok, out.pages = str(target), True, sum(len(pg) for _s, _d, pg, _y in prepared)
    out.note = f"共 {out.pages} 页、标了 {len(anchored)} 处"
    return out


def _fit_marks(on: list):
    """这一页上一个图元都没画出来、却有标记（视口里的东西没画出来）：按标记自己的外接框排版。"""
    from ezdxf.math import BoundingBox2d

    from bll.dwg import to_pdf as T

    box = BoundingBox2d([(x, y) for _m, x, y in on] + [(x + 1.0, y + 1.0) for _m, x, y in on])
    return T.fit_page(box)


def _outline(c, marks: list, anchored: set, srcs: list, shown: list, page_keys: dict) -> None:
    """书签：清单的顺序（玻璃 → 孔 → 门夹 → 待确认），最后是每一页。几份图纸一起时第一层是每一份的名字。"""
    multi = len(srcs) > 1
    for src in srcs:
        base = 0
        if multi:
            c.addOutlineEntry(shown[src], f"f{src}", level=0, closed=False)
            base = 1
        for kind in KINDS:
            mine = [(i, m) for i, m in enumerate(marks) if m.src == src and m.kind == kind and i in anchored]
            if not mine:
                continue
            c.addOutlineEntry(f"{_GROUP_ZH[kind]}（{len(mine)} {_UNIT_ZH[kind]}）", f"g{src}-{kind}",
                              level=base, closed=False)
            for i, m in mine:
                c.addOutlineEntry(m.bookmark, f"b{i}", level=base + 1)
        keys = page_keys.get(src) or []
        if keys:
            c.addOutlineEntry(f"页（{len(keys)} 页）", f"pg{src}", level=base, closed=True)
            for key, title in keys:
                c.addOutlineEntry(title, key, level=base + 1)


# ---------------------------------------------------------------- 给几条出口用的两步

def make(sources, plan: Plan, *, docs=None, names=None, indexes=None, should_stop=None,
         progress=None) -> tuple[str, str]:
    """画到一个临时文件里。返回 (临时 PDF 路径或空串, 没出时的中文原因——一个标记都没有时是空串)。不抛。

    先画到临时文件、清单写好了再挪到清单旁边（`attach`）：清单那一列「图上编号」只在图真画成了才写。
    """
    if not plan.ok:
        return "", ""
    try:
        fd, tmp = tempfile.mkstemp(prefix="编号对照_", suffix=".pdf")
        import os

        os.close(fd)
    except OSError as exc:
        return "", f"临时文件建不了（{errtext.said(exc)}）。"
    try:
        got = render(sources, plan, tmp, docs=docs, names=names, indexes=indexes,
                     should_stop=should_stop, progress=progress)
    except Exception as exc:  # noqa: BLE001 - 编号对照图是附带的一份，画坏了不许拖垮清单本身
        log.exception("编号对照图画不出来：%s", sources)
        got = None
        why = f"画的时候出错了（{errtext.said(exc)}）。"
    else:
        why = got.note
    if got is None or not got.ok:
        try:
            Path(tmp).unlink()
        except OSError:
            pass
        return "", ("已停下。" if got is not None and got.stopped else why)
    return tmp, ""


def attach(tmp: str, why: str, product, *, conn=None, order_id: int | None = None) -> str:
    """把 `make` 画好的那份挪到清单旁边（`companion_path`）、登记进档案。返回接在结果句后面的那一句（可能是空串）。

    `tmp` 空、`why` 也空（一个标记都没有）：什么都不说；清单旁边要是有一份同名的旧对照图（这份清单是覆盖写的），
    删掉——它说的是上一份清单。
    """
    if not product:
        return ""
    dest = companion_path(product)
    if not tmp:
        try:
            if dest.is_file():
                dest.unlink()
        except OSError:
            pass
        return f"编号对照图没出：{why}" if why else ""
    try:
        if dest.exists():
            dest.unlink()
        shutil.move(str(tmp), str(dest))
    except OSError as exc:
        try:
            Path(tmp).unlink()
        except OSError:
            pass
        return f"编号对照图没出：放不到 {dest.parent} 里（{errtext.said(exc)}）。"
    if conn is not None:
        try:
            from bll.store.stores import register_export

            register_export(conn, str(dest), order_id=order_id, doc_kind=DOC_KIND)
        except Exception:  # noqa: BLE001 - 登记失败不动摇产物本身
            log.exception("登记编号对照图失败：%s", dest)
    return f"编号对照图：{dest.name}。"


#: 登记进档案的单据类型：同转格式产物（**不用 export**——交付阶段数的是 export）
DOC_KIND = "converted"
