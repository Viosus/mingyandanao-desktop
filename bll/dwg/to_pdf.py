"""图纸 → PDF / 图片（2026-09-17 用户「现在的 dwg 文件没法转 pdf 和图片」）。

在此之前这条路**一行代码都没有**：全仓只有反方向的 PDF → DXF（`pdf_vector.py`），
格式页对图纸明确拦住并说「图纸只出每张小图一行的文字清单」。用户追问是不是卡在
「没有自动裁切分页」——查下来不是，是整条没写；但**裁切分页确实是绕不开的那一半**，
所以这个模块从一开始就按「先分页、再画」来写。

怎么分页（`mode="auto"` 时从上往下试，第一条成立就用它）
--------------------------------------------------------
1. **图框 / 视口**（`sheet`）：按 `bll/dwg/sheets.py` 切出来的那几张小图逐张裁。
   真实 `01-玻璃加工图_t3.dwg` 是 59 个 A4 图框摆在一个模型空间里，不裁就是一张糊成一团的巨图；
   真实 `02-玻璃编号图.dwg` 是一个布局上摆着 12 个视口（12 张立面图），按布局出就是把一整张 A0
   挤进一页 A4（25 MB 且看不清），按视口切才是 12 页各一张立面。切图那一半已实测 59/59。
   视口的矩形是**图纸空间**坐标，裁的是布局那份记录，所以图签与图框跟着留在页上。
2. **图纸空间布局**（`layout`）：切不出小图时退到这里——一个布局本来就是一张纸。
   也可以明确选它，用来出「整张图纸」那种版式。
3. **整张一页**（`whole`）：既没有布局也切不出图框（手上 6 份真实图纸里有 2 份没有块）。
   **这一条要如实说一句**——人拿到一张挤在 A4 上的总图，得知道这是没分成页，不是图就这样。
4. **按 A4 平铺**（`tile`，要人明确选）：没有图框可切、但整张挤成一页看不清时，
   按「纸上的字不小于 `min_text_mm` 毫米」定一个比例，再把图切成一格一格的 A4。
   `samples/玻璃编号图.dxf` 实测 17700×162205 图纸单位（长条，宽高比 1:9.2）、字高中位 106.5，
   按 1.8 毫米算下来十几页——**所有页共用同一个比例**，拼起来才对得上。
   页数超上限时**回缩比例并如实说字会变小**，不偷偷少切几页。

为什么用 reportlab 不装新东西
----------------------------
- `ezdxf.addons.drawing` 的三个现成后端：matplotlib（没装、重）、pymupdf（**AGPL，商业产品不能用**）、
  svg（零依赖，但只出 SVG，而本仓没有任何 SVG → PDF/PNG 的路）。
- reportlab **本来就是依赖**（`bll/formats/pdf_cn.py` 的表格 PDF 出口），中文字体注册那件麻烦事
  也早在那边解决过。所以这里写一个把 ezdxf 的绘图记录replay 到 reportlab 画布上的后端，
  **不新增任何依赖**；图片再用 `pypdfium2` 把自己出的 PDF 渲成 PNG（那也是现成的）。
- 文字一律按**轮廓**画（`TextPolicy.OUTLINE`）：这样后端只要会画线与多边形就够了，
  不用在 PDF 里凑 CAD 字体——而 CAD 字体（尤其天正那些）本机多半没有，凑必然凑错。
  代价是文字不可选中、文件更大；这是给人看的图纸，不是给人复制文字的（要文字走「提取文字」）。

几份并成一份（`render_pdfs`，2026-10-14 用户「放几份图纸转pdf的时候就问用户是分开转还是并成一份」）
------------------------------------------------------------------------------------------
几份图纸按给的顺序画进**同一张 reportlab 画布**，不是各出一份再拼：pypdfium2 能拼页（`import_pages`），
但**写不了书签**，拼出来的那份左栏是空的；画在同一张画布上，书签照样分两层（每一份的名字 → 它的每一张小图）。
读图、分页、画页与单份走同一段代码（`_prepare` / `_draw_sheets`），两条路说的是同一些话。
一份画不出来就整份不出并点名——要哪几份能出，人选「分开转」（整理页那扇小窗问的就是这个）。

三条口径
--------
- **只画，不判业务**：不认玻璃编号、不读尺寸、不改一个坐标。图上有什么画什么。
- **超上限拒绝，不截断**（同 `pdf_vector` 那条）：截了一半的图纸与完整的图纸从外观上分不出来，
  比不转危险。上限在 `config/dwg.yaml` 的 `render` 段（铁律 4）。
- 读不出 / 画不出一律回中文原因，**不抛**（铁律 6）。

零 Qt、不联网、不落库。
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path

from bll import errtext

#: A4，单位是 PDF 点（1/72 英寸）
_A4_SHORT, _A4_LONG = 595.28, 841.89
#: 页边距（点）
_MARGIN = 18.0
#: 曲线拍平的精度（图纸单位）。越小越圆滑、点越多
_FLATTEN = 0.05

PAGE_MODES = ("auto", "layout", "sheet", "whole", "tile")

#: 分页方式 → 给人看的说法
MODE_ZH = {
    "layout": "按图纸空间的布局分页",
    "sheet": "按图框 / 视口逐张裁切分页",
    "whole": "整张图排成一页",
    "tile": "按 A4 平铺切页",
}

#: 平铺时纸面上的字至少这么高（毫米）。太小就是印出来看不清，等于白印
_MIN_TEXT_MM = 1.8


@dataclass
class RenderResult:
    """转出来的结果。`ok=False` 时 `note` 是中文原因。"""

    path: str = ""
    images: list[str] = field(default_factory=list)
    pages: int = 0
    mode: str = ""
    titles: list[str] = field(default_factory=list)
    note: str = ""
    flags: list[str] = field(default_factory=list)
    ok: bool = False
    #: 人按了「停止」：没出文件（2026-10-04）
    stopped: bool = False
    #: `render_pdf(only=…)` 才填（2026-12-02 车间草稿本）：画了的那几页在这份图纸**全部页**里的页号（从 1 数），
    #: 照先后与 `titles` 一一对应；`page_total` 是照这种分页这份图纸一共几页（这时 `pages` 只是画了的那几页）
    page_nos: list[int] = field(default_factory=list)
    page_total: int = 0


#: 停下来时的那句话（PDF 与图片两条出口同一句）
STOPPED_NOTE = "已停下，这一次没有出文件。"


class _Stopped(BaseException):
    """录制 / 排版途中发现人按了「停止」。

    用 BaseException 不用 Exception：ezdxf 的绘图前端里有几处 `except Exception` 兜着单个实体的
    错误，用 Exception 会被它们当成「这个实体画不出来」吞掉、接着往下画。
    """


def _stop_requested(should_stop) -> bool:
    if should_stop is None:
        return False
    try:
        return bool(should_stop())
    except Exception:  # noqa: BLE001 - 停止判据自己出错就当没按
        return False


def _cfg() -> dict:
    from bll.config import load_dwg_config

    try:
        return (load_dwg_config() or {}).get("render") or {}
    except Exception:  # noqa: BLE001 - 配置坏了不该拦住出图
        return {}


def _limit(name: str, fallback: int) -> int:
    try:
        return int(_cfg().get(name, fallback))
    except (TypeError, ValueError):
        return fallback


def _min_text_mm() -> float:
    """平铺时纸面上的字至少多高（毫米）。**代码层有缺省**——别指望 YAML 里有这一段
    （2026-09-16 对抗式复核记过：升级上来的机器读不到新增的配置段）。"""
    try:
        return max(0.5, float(_cfg().get("min_text_mm", _MIN_TEXT_MM)))
    except (TypeError, ValueError):
        return _MIN_TEXT_MM


# ---------------------------------------------------------------- reportlab 后端

@dataclass(frozen=True)
class PageFit:
    """一页纸上「图纸坐标 → 纸面坐标（点）」的换算：纸面 = 图纸 × k + (dx, dy)。

    **换算只此一处**（2026-10-21 编号对照图）：画图纸的 `_Canvas` 与画编号圈的 `bll/dwg/bubbles`
    都调 `to_paper`——两边各写一份公式，迟早有一边改了另一边没改，圈就画到别处去了。
    `width` / `height` 是这一页纸的大小（点）。
    """

    width: float
    height: float
    k: float
    dx: float
    dy: float

    def to_paper(self, x: float, y: float) -> tuple[float, float]:
        return (x * self.k + self.dx, y * self.k + self.dy)


def fit_page(box) -> PageFit:
    """按一页内容的外接框（ezdxf 的 BoundingBox）定纸张方向与比例：放得下、居中、四边留 `_MARGIN`。"""
    size = box.size
    w, h = max(float(size.x), 1e-9), max(float(size.y), 1e-9)
    page_w, page_h = ((_A4_LONG, _A4_SHORT) if w >= h else (_A4_SHORT, _A4_LONG))
    k = min((page_w - 2 * _MARGIN) / w, (page_h - 2 * _MARGIN) / h)
    dx = (page_w - w * k) / 2.0 - float(box.extmin.x) * k
    dy = (page_h - h * k) / 2.0 - float(box.extmin.y) * k
    return PageFit(page_w, page_h, k, dx, dy)


class _Canvas:
    """把 ezdxf 的绘图记录画到 reportlab 画布上。

    只实现「画线 / 画路径 / 填充」这几样——文字已经在前端被转成轮廓路径了。
    坐标换算走 `PageFit.to_paper`（只此一处）。
    """

    def __init__(self, canvas, fit: PageFit, min_width: float = 0.24) -> None:
        self.c = canvas
        self.fit = fit
        self.min_width = min_width
        self.drawn = 0

    # -- 坐标 --
    def _pt(self, p) -> tuple[float, float]:
        return self.fit.to_paper(p.x, p.y)

    def _pen(self, properties) -> None:
        r, g, b = properties.rgb
        self.c.setStrokeColorRGB(r / 255.0, g / 255.0, b / 255.0)
        self.c.setFillColorRGB(r / 255.0, g / 255.0, b / 255.0)
        # 线宽是毫米，换成点；太细的线打印出来会断，给一个下限
        self.c.setLineWidth(max(self.min_width, float(properties.lineweight) * 72.0 / 25.4))

    # -- BackendInterface --
    def configure(self, config) -> None:
        return

    def set_background(self, color) -> None:
        return          # 白纸，不铺底色（铺了打印会整页糊墨）

    def enter_entity(self, entity, properties) -> None:
        return

    def exit_entity(self, entity) -> None:
        return

    def clear(self) -> None:
        return

    def finalize(self) -> None:
        return

    def draw_point(self, pos, properties) -> None:
        self._pen(properties)
        x, y = self._pt(pos)
        self.c.circle(x, y, max(0.3, self.min_width), stroke=0, fill=1)
        self.drawn += 1

    def draw_line(self, start, end, properties) -> None:
        self._pen(properties)
        x1, y1 = self._pt(start)
        x2, y2 = self._pt(end)
        self.c.line(x1, y1, x2, y2)
        self.drawn += 1

    def draw_solid_lines(self, lines, properties) -> None:
        self._pen(properties)
        for start, end in lines:
            x1, y1 = self._pt(start)
            x2, y2 = self._pt(end)
            self.c.line(x1, y1, x2, y2)
            self.drawn += 1

    def draw_path(self, path, properties) -> None:
        pts = list(path.flattening(distance=_FLATTEN))
        if len(pts) < 2:
            return
        self._pen(properties)
        p = self.c.beginPath()
        x, y = self._pt(pts[0])
        p.moveTo(x, y)
        for q in pts[1:]:
            x, y = self._pt(q)
            p.lineTo(x, y)
        self.c.drawPath(p, stroke=1, fill=0)
        self.drawn += 1

    def draw_filled_polygon(self, points, properties) -> None:
        pts = list(points.vertices())
        if len(pts) < 3:
            return
        self._pen(properties)
        p = self.c.beginPath()
        x, y = self._pt(pts[0])
        p.moveTo(x, y)
        for q in pts[1:]:
            x, y = self._pt(q)
            p.lineTo(x, y)
        p.close()
        self.c.drawPath(p, stroke=0, fill=1)
        self.drawn += 1

    def draw_filled_paths(self, paths, properties) -> None:
        # 文字走的就是这一条（前端把字转成了轮廓）。外圈与内圈（「口」字中间那个洞）
        # 一起交给 reportlab，靠 even-odd 填充规则自己挖洞。
        self._pen(properties)
        p = self.c.beginPath()
        got = False
        for path in paths:
            pts = list(path.flattening(distance=_FLATTEN))
            if len(pts) < 3:
                continue
            x, y = self._pt(pts[0])
            p.moveTo(x, y)
            for q in pts[1:]:
                x, y = self._pt(q)
                p.lineTo(x, y)
            p.close()
            got = True
        if got:
            self.c.drawPath(p, stroke=0, fill=1, fillMode=0)   # 0 = even-odd
            self.drawn += 1

    def draw_image(self, image_data, properties) -> None:
        return          # 图纸里嵌的位图暂不画，见模块文件头「只画不判」


# ---------------------------------------------------------------- 分页

def _open(src: Path, should_stop=None) -> tuple[object, str]:
    """打开图纸（dwg 先转 dxf）。返回 (doc, 中文原因)。转换途中按了停止抛 `_Stopped`。"""
    import ezdxf

    path = src
    if src.suffix.lower() == ".dwg" or _looks_dwg(src):
        from bll.dwg.channels import DwgStopped
        from bll.dwg.service import channel_hint, convert_dwg_to_dxf

        try:
            path = Path(convert_dwg_to_dxf(src, should_stop=should_stop))
        except DwgStopped:
            raise _Stopped() from None
        except Exception as exc:  # noqa: BLE001 - 通道没配好是常态，说人话
            # 原因按通道现状说（2026-09-22）：通道通着时不许说成通道没配。
            # 2026-09-28：那句只在补得出新东西时才接——通道不通时异常本身已经说了
            # 「本机还没有可用的 CAD 通道」，再接一遍同一句就是在屏幕上把原因念两遍。
            hint = channel_hint()
            said = errtext.said(exc)
            extra = "" if hint.rstrip("。") in said else "　" + hint
            return None, f"这份 DWG 转不成 DXF，画不出来：{said}{extra}"
    try:
        doc = ezdxf.readfile(str(path))
    except Exception as exc:  # noqa: BLE001
        print(f"[to_pdf] 读不了 {path}: {exc!r}", file=sys.stderr, flush=True)
        return None, "这份图纸打不开（文件可能损坏，或者是这个版本还读不了）。"
    if path != src:
        from bll.dwg.service import conversion_notes

        # 转换器报告过「几处实体转换失败」的，画出来的图那几处可能缺；说在 flags 里（2026-09-22）
        notes = conversion_notes(path)
        if notes:
            return doc, "NOTE:" + "　".join(notes)
    return doc, ""


def _looks_dwg(p: Path) -> bool:
    try:
        return p.open("rb").read(6).startswith(b"AC10")
    except OSError:
        return False


def _paper_layouts(doc) -> list:
    """有内容的图纸空间布局。空布局不算——它不是一页，只是个没用上的壳。"""
    out = []
    for name in doc.layout_names():
        if name == "Model":
            continue
        lay = doc.layout(name)
        if any(True for _ in lay):
            out.append(lay)
    return out


def _pages_of(doc, src: Path, mode: str, index=None) -> tuple[str, list[tuple[str, object, tuple | None]]]:
    """定分页。返回 (真正用的 mode, [(页名, 要画的 layout, 裁切矩形或 None)])。

    `index`：调用方手上已经有这份图的 `SheetIndex`（编号对照图那条，2026-10-21）就交进来，省一次切图。

    **auto 先按小图切、再退回布局**（2026-09-17 在两份真实图纸上比过）：
    真实 `02-玻璃编号图.dwg` 只有一个布局，上面摆着 12 个视口（12 张立面图）——
    按布局出就是把一整张 A0 挤进一页 A4，25 MB 且看不清；按视口切是 12 页，每页一张立面。
    视口的矩形是**图纸空间**坐标，所以裁的是布局那一份记录，**图签与图框跟着留在页上**。
    """
    if mode in ("auto", "sheet"):
        from bll.dwg.sheets import read_sheet_index

        try:
            index = index if index is not None else read_sheet_index(src, doc=doc)
        except Exception as exc:  # noqa: BLE001 - 切不出来就退回整张
            print(f"[to_pdf] 切图失败 {src}: {exc!r}", file=sys.stderr, flush=True)
            index = None
        sheets = list(getattr(index, "sheets", []) or [])
        if sheets:
            pages = []
            for s in sheets:
                space = doc.modelspace() if s.space == "Model" else doc.layout(s.space)
                pages.append((s.title or f"第 {s.idx} 张", space, s.rect))
            return "sheet", pages
        if mode == "sheet":
            return "sheet", []
    if mode in ("auto", "layout"):
        layouts = _paper_layouts(doc)
        if layouts:
            return "layout", [(lay.name, lay, None) for lay in layouts]
        if mode == "layout":
            return "layout", []
    return "whole", [("整张图", doc.modelspace(), None)]


# ---------------------------------------------------------------- 出 PDF

def render_pdf(src: str | Path, out_path: str | Path, *, mode: str = "auto",
               should_stop=None, progress=None, only=None) -> RenderResult:
    """图纸 → PDF。一页一张小图（怎么分页见模块文件头）。

    `should_stop`（2026-10-04）：人按了「停止」就停——转 DWG 时杀掉转换器、录制途中每画几百个图元
    看一眼、排版时每页之前看一眼。**停下来不出文件**（`stopped=True`，note 是 `STOPPED_NOTE`）：
    半份图纸和完整的图纸从外观上分不出来。原先这两个参数在出口那一层就被吞了，按停止没用，
    59 张小图的加工图要两分多钟、122MB 的编号图第一页出来之前就要 7 分钟。
    `progress(str)`：每排一页报一句「正在排版：第 i / n 页」。
    `only`（2026-12-02 车间草稿本：一张任务单只用得到 59 张小图里的两三张）：只画这几页——页号从 1 数，
    照 `_pages_of` 定的页序（按小图分页时就是清单「每张小图」的序号）。不给 = 全部页，行为逐字不变。
    给了：出来的 PDF 只有这几页（照页号从小到大），`pages` / `titles` 只含画了的，`page_nos` 是它们原来的页号、
    `page_total` 是全部页数；页数上限只算画的这几页；**点了没有的页号就不出并说清**（悄悄少一页，
    调用方照页号对上去的就是另一张图）；平铺的页是现算的，不认 `only`。
    """
    out = RenderResult(mode=mode)
    p = Path(str(src))
    if not p.is_file():
        out.note = f"找不到文件：{p.name}"
        return out
    target = Path(str(out_path))
    try:
        return _render_pdf(p, target, mode, out, should_stop, progress, only)
    except _Stopped:
        # 画布只在最后 save 那一下才落盘，停在这之前就一个字节都没写（不去删目标路径：
        # 那里要是原本就有一份别的文件，不该替人删掉）
        out.path, out.ok, out.stopped, out.pages = "", False, True, 0
        out.note = STOPPED_NOTE
        return out


def _say(progress, text: str) -> None:
    if progress is None:
        return
    try:
        progress(text)
    except Exception:  # noqa: BLE001 - 报进度失败不该拦住出图
        pass


#: 整份图纸一个图元都没画出来时的那句（单份、并成一份两条路同一句）
_NOTHING_DRAWN = "整份图纸一个图元都没画出来（可能是天正这类用代理实体画的图，读不出来）。"
#: 画的途中出了错（图里有还不支持的实体）
_CANNOT_DRAW = "这份图纸画不出来（图里可能有还不支持的实体）。"
#: 没分成页要如实说——人拿到一张挤在 A4 上的总图，得知道这不是图本来的样子
_WHOLE_FLAG = "这份图纸里既没有图纸空间布局、也没切出图框，所以整张排成了一页，看着会比较挤"
_NO_REPORTLAB = "这台机器缺少 reportlab，出不了 PDF 版图纸。"


def _only_pages(pages: list, only, out: RenderResult):
    """`render_pdf(only=…)` 点名的那几页（页号从 1 数、照 `_pages_of` 的页序），照页号从小到大。
    点了没有的页号、一页都没点：回 None，原因写进 `out.note`。"""
    total = len(pages)
    try:
        wanted = sorted({int(n) for n in only})
    except (TypeError, ValueError):
        wanted = []
    bad = [n for n in wanted if not 1 <= n <= total]
    if bad:
        out.note = f"这份图纸一共 {total} 页，没有第 {'、'.join(str(n) for n in bad)} 页，这一次没出 PDF。"
        return None
    if not wanted:
        out.note = "没有点名要出哪几页，这一次没出 PDF。"
        return None
    out.page_nos, out.page_total = wanted, total
    return [pages[n - 1] for n in wanted]


def _prepare(p: Path, mode: str, out: RenderResult, should_stop, progress, max_pages: int, only=None):
    """读图、配中文字体、去白色遮罩、定分页。返回 (doc, 用的分页, 页清单)。

    平铺（`tile`）不在这里定页（页数由 `_draw_tiles` 按比例算），页清单回 None。
    读不出 / 这一次不出时 doc 回 None，原因写进 `out.note`。转换途中按了停止抛 `_Stopped`。
    单份（`render_pdf`）与几份并成一份（`render_pdfs`）共用这一段，两条路说的是同一些话。
    `only`：只留点名的那几页（`render_pdf(only=…)`，见 `_only_pages`）；页数上限算的是留下的这几页。
    """
    _say(progress, "正在读图……")
    doc, why = _open(p, should_stop)
    if _stop_requested(should_stop):
        raise _Stopped()
    if doc is None:
        out.note = why
        return None, "", None
    if why.startswith("NOTE:"):
        out.flags.append(why[len("NOTE:"):])      # 转换器报告的那几处失败实体，随产物一起说
    if not _use_cjk_fonts(doc):
        # 说在明处：这台机器没有中文字体，图上的汉字会印成空心方框（铁律 3/6）
        from bll import fonts

        out.flags.append(fonts.no_cjk_font_said())
    masks = _drop_wipeouts(doc)
    if masks:
        out.flags.append(f"图上有 {masks} 处白色遮罩（索引符号那种），打印时去掉了——"
                         "留着会被一起印成黑块、把符号里的编号盖没")
    if mode == "tile":
        out.mode = "tile"
        if only is not None:
            out.note = "按 A4 平铺出的图不能只出其中几页，这一次没出 PDF。"
            return None, "tile", None
        return doc, "tile", None

    used, pages = _pages_of(doc, p, mode if mode in PAGE_MODES else "auto")
    out.mode = used
    if not pages:
        out.note = ("这份图纸里没有" + ("图纸空间布局" if used == "layout" else "图框或视口")
                    + "，这一次没出 PDF。")
        return None, used, None
    if only is not None:
        pages = _only_pages(pages, only, out)
        if pages is None:
            return None, used, None
    if len(pages) > max_pages:
        out.note = (f"这份图纸要出 {len(pages)} 页，超过上限 {max_pages} 页，没有出。"
                    "**不截断**：出一半的图纸和完整的图纸从外观上分不出来，比不出更危险。"
                    .replace("**", ""))
        return None, used, None
    return doc, used, pages


def _draw_sheets(c, doc, pages, out: RenderResult, *, should_stop=None, progress=None,
                 first: int = 0, level: int = 0, group: tuple | None = None) -> int:
    """按定好的页清单一页一页画到画布 `c` 上，每页挂一个书签。返回画了多少个图元。

    `first`：这一份之前画布上已经有几页（并成一份时书签的锚要全局不重）；
    `level` / `group`：单份时书签是第一层（「1. 图号 图名」）；并成一份时第一层是每一份图纸的名字
    （`group` = (锚, 名字)，挂在这一份的第一页上），小图挂在它下面一层。
    """
    drawn_total = 0
    # **一片空间只录一遍**：59 个图框那张图如果每页重录一次整个模型空间，
    # 就是把最贵的那一步做 59 遍（实测卡到十分钟以上）。录一次，之后每页只
    # 复制记录再裁 —— `Player.copy()` 复制的是画好的图元，不是 DXF 实体。
    recorded: dict[int, object] = {}
    for n_page, (title, space, rect) in enumerate(pages, start=1):
        if _stop_requested(should_stop):
            raise _Stopped()
        _say(progress, f"正在排版：第 {n_page} / {len(pages)} 页……")
        key = id(space)
        if key not in recorded:
            recorded[key] = _record(doc, space, should_stop)[0]
        n = _draw_page(c, recorded[key], rect)
        drawn_total += n
        out.titles.append(title)
        if not n:
            out.flags.append(f"「{title}」这一页上没画出任何东西（这张小图可能本来就是空的）")
        # 书签：每一页挂上小图的标题（图号 + 图名），PDF 阅读器左栏能按图号直接跳
        # ——「每一张图的编号和信息对应上」在 PDF 这一侧就是这个（2026-09-21）。
        # 页序与 Excel 清单「每张小图」的序号一致，两边按序号就能对上（并成一份时序号按每一份自己数）。
        try:
            if group is not None and n_page == 1:
                c.bookmarkPage(group[0])
                c.addOutlineEntry(group[1], group[0], level=0, closed=False)
            mark = f"p{first + n_page}"
            c.bookmarkPage(mark)
            c.addOutlineEntry(f"{n_page}. {title}", mark, level=level, closed=False)
        except Exception:  # noqa: BLE001 - 书签失败不该拦住出图
            pass
        c.showPage()
    return drawn_total


def _render_pdf(p: Path, target: Path, mode: str, out: RenderResult, should_stop,
                progress, only=None) -> RenderResult:
    max_pages = _limit("max_pages", 200)
    doc, used, pages = _prepare(p, mode, out, should_stop, progress, max_pages, only)
    if doc is None:
        return out
    try:
        from reportlab.pdfgen import canvas as _canvas
    except ImportError:
        out.note = _NO_REPORTLAB
        return out

    target.parent.mkdir(parents=True, exist_ok=True)
    c = _canvas.Canvas(str(target))
    if used == "tile":
        try:
            drawn = _draw_tiles(c, doc, doc.modelspace(), out, max_pages,
                                should_stop=should_stop, progress=progress)
            c.save()
        except Exception as exc:  # noqa: BLE001
            print(f"[to_pdf] 平铺 {p} 失败: {exc!r}", file=sys.stderr, flush=True)
            out.note = _CANNOT_DRAW
            return out
        if not drawn:
            out.note = _NOTHING_DRAWN
            return out
        out.path, out.ok = str(target), True
        out.note = f"{MODE_ZH['tile']}，共 {out.pages} 页"
        return out

    try:
        c.setTitle(p.name)
    except Exception:  # noqa: BLE001 - 元数据写不进去不影响出图
        pass
    try:
        drawn_total = _draw_sheets(c, doc, pages, out, should_stop=should_stop, progress=progress)
        c.save()
    except Exception as exc:  # noqa: BLE001 - 画不出来说人话，别把异常摆给用户
        print(f"[to_pdf] 画 {p} 失败: {exc!r}", file=sys.stderr, flush=True)
        out.note = _CANNOT_DRAW
        return out

    out.path, out.pages, out.ok = str(target), len(pages), True
    out.note = f"{MODE_ZH.get(used, used)}，共 {len(pages)} 页"
    if used == "whole":
        out.flags.append(_WHOLE_FLAG)
    if not drawn_total:
        out.ok = False
        # 只出几页时「整份一个图元都没有」是句假话：空的只是点名的这几页
        out.note = _NOTHING_DRAWN if only is None else "点名的这几页上什么都没画出来。"
    return out


# ---------------------------------------------------------------- 几份并成一份

def _prefixed(progress, prefix: str):
    """把「第 i / n 份「名字」：」接在每一句进度前面。"""
    if progress is None:
        return None
    return lambda text: _say(progress, f"{prefix}{text}")


def render_pdfs(srcs, out_path: str | Path, *, mode: str = "auto", names=None,
                should_stop=None, progress=None) -> RenderResult:
    """几份图纸按给的顺序画进**同一份** PDF（2026-10-14 用户「放几份图纸转pdf的时候就问用户是分开转还是并成一份」）。

    每一份照单份的分页办法分页（`mode` 对每一份都管用）；书签分两层：第一层是每一份图纸的名字（`names`，
    没给就用文件名），点开是这一份的每一张小图（「1. 图号 图名」，序号按这一份自己数，同单份那一条）。
    平铺的那一份只挂第一层（单份平铺本来就不挂小图书签）。

    **一份画不出来就整份不出，并点名是哪一份**：几份并在一起最凶的失败是「少了一份而没人发现」
    （同 `content.read_contents` 那条）——要哪几份能出，选「分开转」。
    页数上限（`dwg.yaml` `render.max_pages`）管的是**整份**的页数：并起来超了同样拒绝、不截断。
    画布只在最后 `save` 那一下落盘：停在这之前、或哪一份没成，一个字节都没写。
    """
    items = [Path(str(s)) for s in (srcs or [])]
    shown = [str((names or [])[i]) if i < len(names or []) and (names or [])[i] else items[i].name
             for i in range(len(items))]
    out = RenderResult(mode=mode)
    if not items:
        out.note = "没有要转的图纸。"
        return out
    for p, name in zip(items, shown):
        if not p.is_file():
            out.note = f"找不到文件：{name}"
            return out
    target = Path(str(out_path))
    try:
        return _render_merged(items, shown, target, mode, out, should_stop, progress)
    except _Stopped:
        out.path, out.ok, out.stopped, out.pages = "", False, True, 0
        out.note = STOPPED_NOTE
        return out


def _render_merged(items: list, shown: list, target: Path, mode: str, out: RenderResult,
                   should_stop, progress) -> RenderResult:
    try:
        from reportlab.pdfgen import canvas as _canvas
    except ImportError:
        out.note = _NO_REPORTLAB
        return out
    max_pages = _limit("max_pages", 200)
    total = len(items)
    c = None
    pages_done = 0
    modes: list[str] = []
    for i, (p, name) in enumerate(zip(items, shown), start=1):
        say = _prefixed(progress, f"第 {i} / {total} 份「{name}」：")
        one = RenderResult(mode=mode)
        doc, used, pages = _prepare(p, mode, one, should_stop, say, max_pages)
        if doc is None:
            out.note = f"「{name}」没转出来：{one.note or '读不出来。'}没有并成一份。"
            return out
        if pages is not None and pages_done + len(pages) > max_pages:
            out.note = f"并成一份要出 {pages_done + len(pages)} 页以上，超过上限 {max_pages} 页，没有出。"
            return out
        if c is None:
            target.parent.mkdir(parents=True, exist_ok=True)
            c = _canvas.Canvas(str(target))
            try:
                c.setTitle(f"{shown[0]}等 {total} 份图纸" if total > 1 else shown[0])
            except Exception:  # noqa: BLE001 - 元数据写不进去不影响出图
                pass
        try:
            if used == "tile":
                mark = f"f{i}"
                c.bookmarkPage(mark)
                c.addOutlineEntry(name, mark, level=0, closed=False)
                drawn = _draw_tiles(c, doc, doc.modelspace(), one, max_pages,
                                    should_stop=should_stop, progress=say)
                here = one.pages
            else:
                drawn = _draw_sheets(c, doc, pages, one, should_stop=should_stop, progress=say,
                                     first=pages_done, level=1, group=(f"f{i}", name))
                here = len(pages)
        except Exception as exc:  # noqa: BLE001 - 画不出来说人话
            print(f"[to_pdf] 画 {p} 失败: {exc!r}", file=sys.stderr, flush=True)
            out.note = f"「{name}」没转出来：{_CANNOT_DRAW}没有并成一份。"
            return out
        if not drawn:
            out.note = f"「{name}」没转出来：{_NOTHING_DRAWN}没有并成一份。"
            return out
        pages_done += here
        if pages_done > max_pages:
            out.note = f"并成一份要出 {pages_done} 页以上，超过上限 {max_pages} 页，没有出。"
            return out
        out.titles += [f"{name}：{t}" for t in one.titles]
        out.flags += [f"{name}：{f}" for f in one.flags]
        if used == "whole":
            out.flags.append(f"{name}：{_WHOLE_FLAG}")
        modes.append(used)
        del doc
    if _stop_requested(should_stop):
        raise _Stopped()
    try:
        c.save()
    except Exception as exc:  # noqa: BLE001
        print(f"[to_pdf] 存 {target} 失败: {exc!r}", file=sys.stderr, flush=True)
        out.note = f"PDF 写不进 {target.name}。"
        return out
    out.path, out.pages, out.ok = str(target), pages_done, True
    out.mode = modes[0] if len(set(modes)) == 1 else "mixed"
    out.note = f"{total} 份图纸并成一份，共 {pages_done} 页"
    return out


def _text_height(space) -> float:
    """这一片里文字的中位高度（图纸单位）。没有文字返回 0。"""
    import statistics

    hs: list[float] = []
    for e in space:
        t = e.dxftype()
        if t == "TEXT" and hasattr(e.dxf, "height"):
            hs.append(float(e.dxf.height or 0))
        elif t == "MTEXT" and hasattr(e.dxf, "char_height"):
            hs.append(float(e.dxf.char_height or 0))
    hs = [h for h in hs if h > 0]
    return statistics.median(hs) if hs else 0.0


def _tile_plan(box, text_h: float, max_pages: int) -> tuple[float, int, int, float, float, bool]:
    """定平铺方案。返回 (比例, 列数, 行数, 页宽, 页高, 是不是为了不超页数缩过)。

    比例由「纸上的字不小于 `_MIN_TEXT_MM` 毫米」定；两种纸张方向各算一遍，取页数少的那个。
    """
    w = max(float(box.size.x), 1e-9)
    h = max(float(box.size.y), 1e-9)
    min_mm = _min_text_mm()
    want = (min_mm * 72.0 / 25.4) / text_h if text_h > 0 else 0.0
    best = None
    for page_w, page_h in ((_A4_SHORT, _A4_LONG), (_A4_LONG, _A4_SHORT)):
        usable_w, usable_h = page_w - 2 * _MARGIN, page_h - 2 * _MARGIN
        k = want or min(usable_w / w, usable_h / h)
        cols = max(1, int(-(-(w * k) // usable_w)))
        rows = max(1, int(-(-(h * k) // usable_h)))
        cand = (cols * rows, cols, rows, k, page_w, page_h)
        if best is None or cand[0] < best[0]:
            best = cand
    _n, cols, rows, k, page_w, page_h = best
    shrunk = False
    while cols * rows > max_pages and k > 1e-9:
        # **不偷偷少切几页**：回缩比例，页数降下来，字变小这件事由调用方如实说出去
        k *= 0.8
        shrunk = True
        usable_w, usable_h = page_w - 2 * _MARGIN, page_h - 2 * _MARGIN
        cols = max(1, int(-(-(w * k) // usable_w)))
        rows = max(1, int(-(-(h * k) // usable_h)))
    return k, cols, rows, page_w, page_h, shrunk


def _draw_tiles(c, doc, space, out: RenderResult, max_pages: int, *,
                should_stop=None, progress=None) -> int:
    """按 A4 平铺画。**所有页共用一个比例**，拼起来才对得上。返回画了多少图元。"""
    player, _cfg_unused = _record(doc, space, should_stop)
    box = player.bbox()
    if not box.has_data:
        return 0
    k, cols, rows, page_w, page_h, shrunk = _tile_plan(box, _text_height(space), max_pages)
    usable_w, usable_h = page_w - 2 * _MARGIN, page_h - 2 * _MARGIN
    tile_w, tile_h = usable_w / k, usable_h / k
    x0, y0 = float(box.extmin.x), float(box.extmin.y)
    drawn = 0
    c.setPageSize((page_w, page_h))
    for r in range(rows):
        for col in range(cols):
            if _stop_requested(should_stop):
                raise _Stopped()
            _say(progress, f"正在排版：第 {r * cols + col + 1} / {rows * cols} 页……")
            # 从上往下、从左往右排，和人看图的顺序一致
            left = x0 + col * tile_w
            top = y0 + (rows - r) * tile_h
            part = player.copy()
            part.crop_rect((left, top - tile_h), (left + tile_w, top), distance=_FLATTEN)
            back = _Canvas(c, PageFit(page_w, page_h, k, _MARGIN - left * k, _MARGIN - (top - tile_h) * k))
            part.replay(back)
            drawn += back.drawn
            out.titles.append(f"第 {r + 1} 行 第 {col + 1} 列")
            c.showPage()
            c.setPageSize((page_w, page_h))
    out.pages = cols * rows
    out.flags.append(f"整张图按 A4 切成 {rows} 行 {cols} 列，所有页是同一个比例")
    if shrunk:
        out.flags.append(f"为了不超过 {max_pages} 页，比例回缩过，纸面上的字会比 "
                         f"{_min_text_mm()} 毫米小")
    return drawn


#: AutoCAD / 天正那边常见的中文字形文件。**本机不会有**（它们是 CAD 自带的 SHX 矢量字库），
#: 不换成系统字体的话，ezdxf 退回 arial.ttf——而 Arial 没有中文，图上每个汉字都印成空心方框。
_CAD_FONTS = (
    "gbcbig.shx", "gbenor.shx", "hztxt.shx", "hzfs.shx", "hzst.shx", "hzdx.shx",
    "txt.shx", "simplex.shx", "romans.shx", "st.shx", "chinese.shx",
    "tssdeng.shx", "tssdchn.shx", "superos.shx",
)


def _cjk_font_file() -> str:
    """本机能画中文的字体文件名。找不到返回空串。

    候选与 `bll/formats/pdf_cn.py` 同一份（`bll/fonts.py`）：Windows 自带的那三个，Linux（网页版服务器）上装的那几个。
    原先排在最前的「配置指定的」（paths.yaml 的 `pdf_font_path`）2026-10-04 随 D13 删了——指向本机文件的配置项，用户 09-15 拍板不留。
    """
    from ezdxf.fonts import fonts

    from bll import fonts as cjk

    names = [name for name, _said in cjk.WINDOWS_FONTS] + [Path(p).name for p, _said in cjk.LINUX_FONTS]
    fm = fonts.font_manager
    for name in names:
        try:
            if fm.has_font(name):
                return name
        except Exception:  # noqa: BLE001
            continue
    return ""


def _use_cjk_fonts(doc) -> str:
    """让图上的中文画得出来。返回用的字体文件名；找不到返回空串（调用方要如实说一句）。

    两件事一起做，缺一不可（2026-09-17 在真实加工图上逐张试出来的）：
    1. **把 CAD 的 SHX 字库映射到系统中文字体**（`add_synonyms`），并把兜底字体也换成它；
    2. **把每个文字样式的字体都改成它**——真实图纸里有个样式名就叫「黑体」，
       而它的 font 写的是 `arial.ttf`；只做第 1 步的话，那一族文字仍然是方框
       （实测：图签整行、项目名称、「外视面」都还是方框，技术要求那几条倒是好了）。

    **只改内存里这一份**，不写回 DXF（转换缓存里那份一个字节不动）。
    代价：英文数字也跟着用中文字体画，字形与原图略有出入——比印成方框强得多。
    """
    from ezdxf.fonts import fonts

    ttf = _cjk_font_file()
    if not ttf:
        return ""
    fm = fonts.font_manager
    # 兜底字体先换（各写各的 try）：ezdxf 1.1.x（Win7 那套）的字体管理器没有 `add_synonyms`，原先两句写在同一个 try 里，
    # 前一句一抛、兜底也没换上——SHX 字库与图上没装的字体全落到 ezdxf 自己挑的兜底上，那台电脑上它没有中文就是一图方框
    # （2026-12-02 在 Python 3.8 + ezdxf 1.1.4 上跑全套测试照出来的）。本机找不到的字体名都走兜底，所以这一句在老版本上
    # 就顶了「把 SHX 映射到中文字体」那件事。
    try:
        fm._fallback_font_name = ttf        # noqa: SLF001 - 没有公开接口设兜底字体
    except Exception as exc:  # noqa: BLE001 - 换不上还有第 2 步兜着
        print(f"[to_pdf] 兜底字体没换上: {exc!r}", file=sys.stderr, flush=True)
    add_synonyms = getattr(fm, "add_synonyms", None)
    if add_synonyms is not None:
        try:
            add_synonyms({ttf: name for name in _CAD_FONTS})
        except Exception as exc:  # noqa: BLE001 - 映射不上还有兜底字体与第 2 步
            print(f"[to_pdf] 字体映射失败: {exc!r}", file=sys.stderr, flush=True)
    for style in doc.styles:
        try:
            style.dxf.font = ttf
            if style.dxf.hasattr("bigfont"):
                style.dxf.bigfont = ""
        except Exception:  # noqa: BLE001 - 单个样式改不了就算了，别拖垮整张图
            continue
    return ttf


def _drop_wipeouts(doc) -> int:
    """把 WIPEOUT（白色遮罩）从这份内存副本里删掉。返回删了几个。

    **不删就是一团团黑疙瘩**（2026-09-17 在真实编号图上实见）：ezdxf 画 WIPEOUT 的做法是
    「把颜色设成当前布局的背景色，再填一个多边形」——也就是拿白色盖掉底下的东西；
    而我们为了打印把颜色策略设成了「一律黑」，那块白就被一起涂成了黑。
    真实图上 34 个遮罩，每个都是索引符号（「1 / JD-607」这种）身上的一块，
    盖出来的效果是：符号变成实心黑饼，编号看不见了。

    遮罩的用处只是让符号压在图上时底下干净，**打印时丢掉它只会露出底图**，
    信息只多不少；而涂黑是实打实地盖掉内容。删了要如实说一句。
    """
    n = 0
    spaces = [doc.modelspace()]
    spaces += [doc.layout(name) for name in doc.layout_names() if name != "Model"]
    for space in spaces:
        for e in list(space.query("WIPEOUT")):
            try:
                space.delete_entity(e)
                n += 1
            except Exception:  # noqa: BLE001 - 删不掉就留着，别拖垮整张图
                continue
    for blk in doc.blocks:
        for e in list(blk.query("WIPEOUT")):
            try:
                blk.delete_entity(e)
                n += 1
            except Exception:  # noqa: BLE001
                continue
    return n


def _record(doc, space, should_stop=None, *, color: bool = False):
    """把一片空间录一遍（文字转轮廓、黑白）。返回 (player, 配置)。

    `should_stop`：录制是最慢的一步（122MB 编号图的布局上 12 个视口要录 6 分多钟，视口是绘图前端
    在里面一个个画的，外面插不进去），所以在**记录器**里每收几百个图元看一眼，按了就抛 `_Stopped`。
    `color`（2026-12-02）：照实体的颜色画（白纸上的白色换成黑色）——屏幕上的预览要看得出哪条是标注、哪条是玻璃；
    出 PDF 那几条路不给，照旧一律黑。
    """
    from ezdxf.addons.drawing import Frontend, RenderContext
    from ezdxf.addons.drawing.config import (
        BackgroundPolicy,
        ColorPolicy,
        Configuration,
        TextPolicy,
    )
    from ezdxf.addons.drawing.recorder import Recorder

    # 一律黑白：图纸是拿去打印看的。`color` 时照实体的颜色——底色定成白纸之后，绘图前端自己把 7 号色画成黑的，
    # 所以用 COLOR；用 COLOR_SWAP_BW 反倒把它换回白色、整张图只剩彩色的字（2026-12-02 实见）
    cfg = Configuration(
        # 文字转轮廓：后端只要会画线就够（见文件头）；预览要看着像 CAD 屏幕上那样，字填实
        text_policy=TextPolicy.FILLING if color else TextPolicy.OUTLINE,
        background_policy=BackgroundPolicy.WHITE,
        color_policy=ColorPolicy.COLOR if color else ColorPolicy.BLACK,
    )
    rec = _stoppable_recorder(Recorder, should_stop)
    Frontend(RenderContext(doc), rec, config=cfg).draw_layout(space, finalize=True)
    return rec.player(), cfg


def record_doc(doc, space=None, *, color: bool = True, should_stop=None):
    """把**内存里**的一份文档录一遍，交回绘图记录（Player）；`space` 不给就是模型空间。

    2026-12-02（手画图转绘）：确认窗的实时预览、设置页「绘图标准」的示例图、开发期看图的 `tools/cad_look.py`
    都要画一份还没落盘的文档，而 `render_pdf` 只吃文件路径。录之前照 `render_pdf` 那样先换中文字体、
    删掉遮罩——**改的是交进来的这一份**，所以调用方交的应当是一份只为画图建的文档。
    交回的记录由调用方回放到自己的画布上（`paint`，或界面那边照 `_Canvas` 那几个方法写的 QPainter 画布）。
    录不出来抛原样的异常，调用方自己说人话。
    """
    _use_cjk_fonts(doc)
    _drop_wipeouts(doc)
    player, _cfg_unused = _record(doc, space if space is not None else doc.modelspace(), should_stop, color=color)
    return player


def paint(c, player, fit: PageFit) -> int:
    """把一份绘图记录按给定的换算画到 reportlab 画布上，返回画了多少个图元（不设纸张大小、不翻页）。"""
    back = _Canvas(c, fit)
    player.replay(back)
    return back.drawn


#: 记录器每收这么多个图元 / 实体看一眼「停止」
_STOP_CHECK_EVERY = 256


def _stoppable_recorder(recorder_cls, should_stop):
    """没给 should_stop 就是原样的记录器；给了就换成会看停止键的子类。

    只覆盖 `store`（每个图元都经过它）与 `enter_entity`（画不出东西的实体也经过它）——
    这两个在 ezdxf 1.1.4（Win7 版）与 1.4.4 上都有，签名都不碰，原样转给父类。
    """
    if should_stop is None:
        return recorder_cls()

    class _StoppableRecorder(recorder_cls):
        _ticks = 0

        def _tick(self) -> None:
            self._ticks += 1
            if self._ticks % _STOP_CHECK_EVERY == 0 and _stop_requested(should_stop):
                raise _Stopped()

        def store(self, *args, **kwargs):
            self._tick()
            return super().store(*args, **kwargs)

        def enter_entity(self, *args, **kwargs):
            self._tick()
            return super().enter_entity(*args, **kwargs)

    return _StoppableRecorder()


def _draw_page(c, source, rect) -> int:
    """画一页，返回画了多少个图元（`draw_page` 的老接口）。"""
    return draw_page(c, source, rect)[0]


def draw_page(c, source, rect) -> tuple[int, PageFit | None]:
    """画一页。`source` 是已经录好的 Player；`rect` 非空就先裁到那一块。

    返回 (画了多少个图元, 这一页的换算)；一个图元都没有时换算是 None、纸张大小也没设。
    **裁之前先复制**——Player 的裁切是原地改的，不复制就会把后面几页要用的那份记录一起裁没。
    编号对照图（`bll/dwg/bubbles`）拿回来的换算往这一页上画编号圈。
    """
    player = source.copy() if rect else source
    if rect:
        x0, y0, x1, y1 = rect
        player.crop_rect((x0, y0), (x1, y1), distance=_FLATTEN)
    box = player.bbox()
    if not box.has_data:
        return 0, None

    fit = fit_page(box)
    c.setPageSize((fit.width, fit.height))
    back = _Canvas(c, fit)
    player.replay(back)
    return back.drawn, fit


# ---------------------------------------------------------------- 出图片

def render_images(src: str | Path, out_dir: str | Path, *, mode: str = "auto",
                  dpi: int = 150, stem: str = "", should_stop=None,
                  progress=None) -> RenderResult:
    """图纸 → PNG（一页一张）。

    **先出 PDF 再渲成图**：PDF 那一步已经把分页与排版做完了，渲图用的是本仓一直在用的
    pypdfium2，不另起一套（两套排版迟早不一样）。
    """
    import tempfile

    out = RenderResult(mode=mode)
    folder = Path(str(out_dir))
    folder.mkdir(parents=True, exist_ok=True)
    name = stem or Path(str(src)).stem
    with tempfile.TemporaryDirectory() as tmp:
        pdf = render_pdf(src, Path(tmp) / "图纸.pdf", mode=mode, should_stop=should_stop,
                         progress=progress)
        if not pdf.ok:
            return pdf
        out.mode, out.titles, out.flags = pdf.mode, pdf.titles, list(pdf.flags)
        try:
            import pypdfium2 as pdfium
        except ImportError:
            out.note = "这台机器缺少 pypdfium2，出不了图片。"
            return out
        scale = max(0.5, min(float(dpi), float(_limit("max_dpi", 600)))) / 72.0
        from bll import pdfium_guard

        try:
            # pdfium 不是线程安全的（bll/pdfium_guard）：开、每一页渲染、关各在锁里一段；
            # 停不停、报进度、存 PNG 都在段外
            with pdfium_guard.held():
                doc = pdfium.PdfDocument(str(pdf.path))
            try:
                with pdfium_guard.held():
                    total = len(doc)
                for i in range(total):
                    if _stop_requested(should_stop):
                        raise _Stopped()
                    _say(progress, f"正在出图片：第 {i + 1} / {total} 张……")
                    with pdfium_guard.held():     # 开页一段、渲染一段
                        page = doc[i]
                    with pdfium_guard.held():
                        try:
                            img = pdfium_guard.render_pil(page, scale=scale)
                        finally:
                            page.close()
                    one = folder / (f"{name}_第{i + 1}页.png" if total > 1 else f"{name}.png")
                    img.save(str(one))
                    out.images.append(str(one))
            finally:
                with pdfium_guard.held():
                    pdfium_guard.close_quietly(doc)
        except _Stopped:
            for one in out.images:          # 已经出的那几张也不留：半套图片同样分不出缺了哪几张
                try:
                    Path(one).unlink()
                except OSError:
                    pass
            out.images, out.path, out.ok, out.stopped = [], "", False, True
            out.note = STOPPED_NOTE
            return out
        except Exception as exc:  # noqa: BLE001
            print(f"[to_pdf] 渲图失败 {src}: {exc!r}", file=sys.stderr, flush=True)
            out.note = "图画出来了，但渲成图片这一步失败了。"
            return out
    out.pages, out.ok = len(out.images), bool(out.images)
    out.path = out.images[0] if out.images else ""
    out.note = f"{MODE_ZH.get(out.mode, out.mode)}，共 {out.pages} 张图（{dpi} dpi）"
    return out
