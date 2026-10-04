"""矢量 PDF 图纸 → DXF（2026-09-14 用户「把 pdf 图转 CAD 做进我的应用」）。

定位
----
`bll/dwg` 写图侧的第四条路，与 `numbering_plan`（参数化编号图）、`raster_underlay`
（原图底图）、`sketch_vector`（手绘自动描线）并列。前三条的输入都是数据或照片，
这一条的输入是**已经画好的矢量图**——所以它是这几条里**唯一不用猜的**：
PDF 里存的就是精确坐标，抽出来写进 DXF 是等价变换，不是识别。

实测依据（2026-09-14，都在真实厂图上跑的）
------------------------------------------
- 真实加工图的一个 A4 图幅（`01-玻璃加工图_t3.dwg` 的 BLJG-101，DIMENSION 已炸开）
  按 1:5 打成 PDF 再抽回来：**折线 230 条 / 文字 43 条，与喂进去的一条不差**，0.30 秒；
  写成 DXF 再用同一份代码重画成 PDF，两份逐像素比差异 2.57%（全是边缘抗锯齿），肉眼无法区分。
- 用 `samples/玻璃编号图.dxf`（511 实体）走 DXF→PDF→读回：150/150 多段线、361/361 文字
  一字不差，包围盒误差中位 0.0052 mm。

为什么用 pdfium 不用 pdfplumber
-------------------------------
- **速度**：真实 11.5MB 矢量 PDF（182 万个路径分段）pdfium 全量取点 32 秒，pdfplumber 同一件事
  一页就要 8.6 秒且内存高一个量级。
- **文字**：pdfium 给**整串**文字与**真字号**；pdfplumber 逐字符给，且 `char["size"]`
  对旋转过的字是错的（10pt 的字转 90 度报 5.56）、`char["adv"]` 是文本空间的推进量，
  要自己乘矩阵尺度才是页面上的推进量。图纸上全是旋转标注，逐字符拼串实测会把相邻标注
  揉成「1数61量4.27片5×3554」。
- 代价：pdfium **不应用 `/Rotate`**（pdfplumber 会），要自己转——见 `_rotate_page`。

四条坐标口径（踩过才写下来的）
------------------------------
1. `FPDFPathSegment_GetPoint` 给的是**对象空间**，必须乘 `FPDFPageObj_GetMatrix`；
   Form 子对象的矩阵**不含**父矩阵，要父×子复合。
2. **PDF 与 DXF 的 y 都向上，不翻 y**。别照抄 `sketch_vector.write_dxf` 里的 `h - y`
   ——那是像素坐标（原点在左上）才要翻。
3. 文字角度取 `atan2(M[1], M[0])`，字高取 `fontsize × hypot(M[0], M[1])`（矩阵带缩放）。
4. 单位：DXF 里 **1 单位 = 1 pt**，`mm_per_pt` 为 None 时不乘任何东西、也**不写 `$INSUNITS`**
   ——不声明单位比声明一个错的诚实（铁律 3）。给了比例才乘、才写 `$INSUNITS=4`。

两道确定性闸门（铁律 1）
------------------------
- **不是矢量图纸的一律不转**：扫描件、以及「扫描图上描了几条线」那种，转出来只有那几条线、
  图纸主体静默丢光。判据在 `bll/dwg/pdf_classify.py`。
- **太大的不转**：真实 11.5MB 矢量 PDF 转出来是 **116MB DXF、107 秒**。上限 80 万个顶点
  当初是照本仓自己的读图页（`geometry.extract_geometry`，那一页只画得出其中 44%）定的；
  2026-09-28 读图纠错连同 geometry 整个删掉之后，这个数留在 `_DEFAULTS` 里自己管着——
  理由换成了产物本身：一个上百 MB、转一次近两分钟的 DXF，打开的人也看不全、
  又看不出缺了什么。所以**超限直接拒绝并说清数字与上限是哪一格**，
  不做静默截断（截断后的图纸和完整的图纸从外观上分不出来）。

零 Qt、不读库、不联网（铁律 9）。全部返回中文说明，不抛（铁律 6）。
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path

#: 图层名（DXF 里人看到的）。与 sketch_vector 的「自动描线 / 原图底图」同一风格。
LAYER_LINE = "PDF-线条"
LAYER_TEXT = "PDF-文字"
#: 中文文字样式：口径同 numbering_plan（DXF 默认的 txt.shx 打开是问号方框）
TEXT_STYLE = "ERPF-中文"
TEXT_FONT = "simhei.ttf"

_DEFAULTS: dict = {
    "max_points": 800_000,        # 顶点上限（原与已删的 geometry.MAX_POINTS 对齐，数不变）
    "min_polyline_pts": 2,        # 少于这么多点的路径丢掉
    "with_text": True,            # 要不要把图上的文字也写进 DXF
    "text_layer_by_angle": False, # 预留：按角度分层（第一版不分）
}


@dataclass
class PdfText:
    """图上的一条文字。坐标是**页面坐标、y 向上、单位 pt**。"""

    text: str = ""
    x: float = 0.0
    y: float = 0.0
    angle_deg: float = 0.0
    height_pt: float = 0.0
    cid_broken: bool = False      # 字体没有 ToUnicode，抽出来是控制字符，不可信


@dataclass
class PdfPage:
    """一页矢量 PDF 抽出来的东西。折线坐标 y 向上、单位 pt、已应用对象矩阵与页面旋转。"""

    polylines: list = field(default_factory=list)      # list[list[tuple[float, float]]]
    texts: list = field(default_factory=list)          # list[PdfText]
    page_pt: tuple = (0.0, 0.0)
    rotation: int = 0
    points: int = 0
    error: str = ""

    @property
    def bbox(self) -> tuple:
        xs = [p[0] for line in self.polylines for p in line]
        ys = [p[1] for line in self.polylines for p in line]
        if not xs:
            return (0.0, 0.0, 0.0, 0.0)
        return (min(xs), min(ys), max(xs), max(ys))


def load_params(overrides: dict | None = None) -> dict:
    """缺省 ← `config/dwg.yaml` 的 `pdf_vector` 段 ← 调用方 overrides（铁律 4）。"""
    params = dict(_DEFAULTS)
    try:
        from bll.config import load_dwg_config

        cfg = (load_dwg_config() or {}).get("pdf_vector")
    except Exception:                       # noqa: BLE001
        cfg = None
    for src in ((cfg if isinstance(cfg, dict) else {}), (overrides or {})):
        for key, value in src.items():
            if key not in _DEFAULTS:
                continue
            try:
                params[key] = type(_DEFAULTS[key])(value)
            except (TypeError, ValueError):
                continue
    return params


# ---------------------------------------------------------------- 读

def _rotate_page(rotation: int, w: float, h: float):
    """页面旋转（`/Rotate`）→ 一个把内容坐标搬到「人看到的那个样子」的函数。

    pdfium 给的是内容流坐标，**不吃 `/Rotate`**；pdfplumber 吃。两边混用必错位
    （实测同一条线四个旋转版本 pdfium 四次都给同一组坐标）。`w/h` 是**未旋转**的页面尺寸。
    """
    r = int(rotation) % 360
    if r == 90:
        return lambda x, y: (y, w - x), (h, w)
    if r == 180:
        return lambda x, y: (w - x, h - y), (w, h)
    if r == 270:
        return lambda x, y: (h - y, x), (h, w)
    return lambda x, y: (x, y), (w, h)


def read_page(pdf_path: str | Path, *, page_no: int = 1,
              params: dict | None = None) -> PdfPage:
    """把一页矢量 PDF 抽成折线与文字。`page_no` 从 1 起。读不出返回 error 非空的空页。"""
    import ctypes

    p = Path(str(pdf_path))
    if not p.is_file():
        return PdfPage(error=f"找不到文件：{p.name}")
    try:
        import pypdfium2 as pdfium
        import pypdfium2.raw as raw
    except ImportError:
        return PdfPage(error="这台机器缺少 pypdfium2，读不了 PDF 里的矢量图形。")

    cfg = load_params(params)
    min_pts = max(2, int(cfg["min_polyline_pts"]))
    want_text = bool(cfg["with_text"])
    from bll import pdfium_guard

    # pdfium 不是线程安全的（bll/pdfium_guard）：开、取点、关都在锁里；稠密图纸一页几十万个
    # 顶点要 7～10 秒，取点循环里 `breathe()`——攥够一小段就放一下，界面线程上的判档不跟着等
    with pdfium_guard.held():
        try:
            doc = pdfium.PdfDocument(str(p))
        except Exception as exc:            # noqa: BLE001
            doc, open_name = None, type(exc).__name__
    if doc is None:
        return PdfPage(error=f"这份 PDF 打不开（可能已损坏）：{open_name}")

    polylines: list = []
    texts: list = []
    fail = None
    text_page = None
    empty = False
    rotation, page_pt = 0, (0.0, 0.0)
    try:
        with pdfium_guard.held():
            if len(doc) == 0:
                empty = True
            else:
                idx = max(0, min(int(page_no) - 1, len(doc) - 1))
                page = doc[idx]
                rotation = int(raw.FPDFPage_GetRotation(page.raw)) * 90
                # pdfium 的 get_width/get_height 已按旋转给「看到的」尺寸；旋转公式要未旋转的那对
                vis_w, vis_h = float(page.get_width()), float(page.get_height())
                raw_w, raw_h = (vis_h, vis_w) if rotation % 180 == 90 else (vis_w, vis_h)
                place, page_pt = _rotate_page(rotation, raw_w, raw_h)

                text_page = raw.FPDFText_LoadPage(page.raw) if want_text else None
                mat = raw.FS_MATRIX()
                fx, fy = ctypes.c_float(), ctypes.c_float()
                fsize = ctypes.c_float()

                def walk(obj, pm) -> None:
                    kind = raw.FPDFPageObj_GetType(obj)
                    ok = raw.FPDFPageObj_GetMatrix(obj, ctypes.byref(mat))
                    m = (mat.a, mat.b, mat.c, mat.d, mat.e, mat.f) if ok else (1, 0, 0, 1, 0, 0)
                    # 父矩阵 × 子矩阵（Form 的子对象矩阵不含父矩阵）
                    comp = (pm[0] * m[0] + pm[2] * m[1], pm[1] * m[0] + pm[3] * m[1],
                            pm[0] * m[2] + pm[2] * m[3], pm[1] * m[2] + pm[3] * m[3],
                            pm[0] * m[4] + pm[2] * m[5] + pm[4], pm[1] * m[4] + pm[3] * m[5] + pm[5])

                    def apply(x, y):
                        return place(comp[0] * x + comp[2] * y + comp[4],
                                     comp[1] * x + comp[3] * y + comp[5])

                    if kind == raw.FPDF_PAGEOBJ_PATH:
                        n_seg = raw.FPDFPath_CountSegments(obj)
                        cur: list = []
                        for i in range(n_seg):
                            seg = raw.FPDFPath_GetPathSegment(obj, i)
                            seg_type = raw.FPDFPathSegment_GetType(seg)
                            raw.FPDFPathSegment_GetPoint(seg, ctypes.byref(fx), ctypes.byref(fy))
                            pt = apply(fx.value, fy.value)
                            if seg_type == raw.FPDF_SEGMENT_MOVETO:
                                if len(cur) >= min_pts:
                                    polylines.append(cur)
                                cur = [pt]
                            else:
                                cur.append(pt)
                            if raw.FPDFPathSegment_GetClose(seg) and cur:
                                cur.append(cur[0])
                            if i and not i & 0x7FF:  # 一条路径上万段的也在中间放一下
                                pdfium_guard.breathe()
                        if len(cur) >= min_pts:
                            polylines.append(cur)
                    elif kind == raw.FPDF_PAGEOBJ_FORM:
                        for i in range(raw.FPDFFormObj_CountObjects(obj)):
                            walk(raw.FPDFFormObj_GetObject(obj, i), comp)
                            if i and not i & 0xFF:
                                pdfium_guard.breathe()
                    elif kind == raw.FPDF_PAGEOBJ_TEXT and text_page is not None:
                        need = raw.FPDFTextObj_GetText(obj, text_page, None, 0)
                        if need <= 2:
                            return
                        buf = ctypes.create_string_buffer(need)
                        raw.FPDFTextObj_GetText(
                            obj, text_page, ctypes.cast(buf, ctypes.POINTER(ctypes.c_ushort)), need)
                        s = buf.raw[:need - 2].decode("utf-16-le", "replace")
                        if not s.strip():
                            return
                        raw.FPDFTextObj_GetFontSize(obj, ctypes.byref(fsize))
                        x, y = place(comp[4], comp[5])
                        # 页面旋转也要加到文字角度上，否则字躺着
                        angle = math.degrees(math.atan2(comp[1], comp[0])) + rotation
                        scale = math.hypot(comp[0], comp[1]) or 1.0
                        texts.append(PdfText(text=s, x=x, y=y,
                                             angle_deg=round(angle % 360, 4),
                                             height_pt=round(fsize.value * scale, 4),
                                             cid_broken=_looks_cid_broken(s)))

                for i in range(raw.FPDFPage_CountObjects(page.raw)):
                    walk(raw.FPDFPage_GetObject(page.raw, i), (1, 0, 0, 1, 0, 0))
                    if not i & 0xFF:
                        pdfium_guard.breathe()
    except Exception as exc:                # noqa: BLE001 - 细节进日志，界面给人话（下面说）
        fail = exc
    finally:
        with pdfium_guard.held():
            # 裸句柄 pypdfium2 不登记，关文档时不会替它关：先关它，再关文档（连带页）
            if text_page is not None:
                try:
                    raw.FPDFText_ClosePage(text_page)
                except Exception:           # noqa: BLE001
                    pass
            pdfium_guard.close_quietly(doc)
    if fail is not None:
        import sys

        print(f"[pdf_vector] {p.name} 抽取异常: {fail!r}", file=sys.stderr, flush=True)
        return PdfPage(error="读这份 PDF 的矢量图形时出错了。")
    if empty:
        return PdfPage(error="这份 PDF 一页都没有。")

    return PdfPage(polylines=polylines, texts=texts, page_pt=page_pt, rotation=rotation,
                   points=sum(len(line) for line in polylines))


def _looks_cid_broken(text: str) -> bool:
    """字体没有 ToUnicode 时 pdfium 给的是原始 CID（控制字符），看着像文本更危险。

    pdfplumber 在同样情形下给字面量 `(cid:N)`，一眼能看出来；pdfium 不会，所以这里自己判。
    """
    if not text:
        return False
    bad = sum(1 for ch in text if ord(ch) < 0x20 and ch not in "\t\n\r")
    return bad > 0 and bad >= len(text.strip()) / 2


# ---------------------------------------------------------------- 写

def _new_doc(version: str):
    """同 `sketch_vector._new_doc`：config 里写的是 ODA 的 ACAD2018，ezdxf 只认 R2018。"""
    import ezdxf
    from ezdxf.lldxf.const import DXFVersionError

    v = str(version or "").strip().upper()
    if v.startswith("ACAD"):
        v = "R" + v[4:]
    try:
        return ezdxf.new(v, setup=True)
    except (DXFVersionError, ValueError):
        return ezdxf.new("R2010", setup=True)


def write_dxf(page: PdfPage, out_path: str | Path, *, mm_per_pt: float | None = None,
              dxf_version: str = "ACAD2018", params: dict | None = None) -> Path:
    """折线与文字 → DXF。`mm_per_pt` 为 None 时 1 单位 = 1 pt 且不声明单位。"""
    import ezdxf  # noqa: F401 - _new_doc 里用

    out = Path(str(out_path))
    out.parent.mkdir(parents=True, exist_ok=True)
    k = float(mm_per_pt) if mm_per_pt else 1.0

    doc = _new_doc(dxf_version)
    # 4 = 毫米，0 = 未指定。**没定比例时必须显式写 0**——`ezdxf.new(setup=True)` 的缺省是
    # 6（米），不写就等于对着一张 1 单位 = 1 点的图声明「单位是米」，正是铁律 3 要挡的编数
    # （2026-09-14 实测：不写这一句，不定比例的产物 $INSUNITS=6）。
    doc.header["$INSUNITS"] = 4 if mm_per_pt else 0
    if LAYER_LINE not in doc.layers:
        doc.layers.add(LAYER_LINE, color=7)
    if LAYER_TEXT not in doc.layers:
        doc.layers.add(LAYER_TEXT, color=2)
    if TEXT_STYLE not in doc.styles:
        try:
            doc.styles.add(TEXT_STYLE, font=TEXT_FONT)
        except Exception:                   # noqa: BLE001 - 字体加不上仍出图，CAD 会自行回落
            pass
    msp = doc.modelspace()
    for line in page.polylines:
        pts = [(x * k, y * k) for x, y in line]
        if len(pts) == 2:
            msp.add_line(pts[0], pts[1], dxfattribs={"layer": LAYER_LINE})
        else:
            msp.add_lwpolyline(pts, dxfattribs={"layer": LAYER_LINE})
    for t in page.texts:
        if t.cid_broken:
            continue                        # 抽出来是乱码就不写进图，省得看着像真的（铁律 3）
        entity = msp.add_text(t.text, height=max(t.height_pt * k, 1e-6),
                              dxfattribs={"layer": LAYER_TEXT, "style": TEXT_STYLE,
                                          "rotation": t.angle_deg})
        entity.set_placement((t.x * k, t.y * k))
    doc.saveas(str(out))
    return out


# ---------------------------------------------------------------- 入口

def pdf_to_dxf(pdf_path: str | Path, out_path: str | Path, *, page_no: int = 1,
               mm_per_pt: float | None = None, dxf_version: str = "ACAD2018",
               params: dict | None = None) -> tuple[str, str, dict]:
    """矢量 PDF → DXF。返回 (路径, 中文说明, 统计)；**失败路径为空串、不抛**（本仓惯例）。

    两道闸门（都会给出可以直接上界面的中文理由）：
    ① 不是矢量图纸的不转（`pdf_classify`）；② 顶点数超上限的不转（见文件头）。
    """
    from bll.dwg import pdf_classify

    p = Path(str(pdf_path))
    cfg = load_params(params)
    ok, why = pdf_classify.can_convert(p, page_no=page_no)
    if not ok:
        return "", why, {}

    page = read_page(p, page_no=page_no, params=params)
    if page.error:
        return "", page.error, {}
    if not page.polylines and not page.texts:
        return "", "这一页里没有抽到任何图形或文字，转出来会是一张空图。", {}

    cap = int(cfg["max_points"])
    if page.points > cap:
        # 只说结果与原因（2026-09-28 起界面文字不接下一步）；上限是哪一格要点名，
        # 那是数据不是指路（tests/test_pdf_to_cad 钉着「顶点」与「max_points」）
        return "", (f"这一页有 {page.points:,} 个顶点，超过上限 {cap:,}"
                    "（config/dwg.yaml 里 pdf_vector 段的 max_points），没有转。"), {
            "points": page.points, "cap": cap}

    try:
        written = write_dxf(page, out_path, mm_per_pt=mm_per_pt,
                            dxf_version=dxf_version, params=params)
    except OSError as exc:
        return "", f"DXF 写不出去：{exc}", {}
    except Exception as exc:                # noqa: BLE001
        import sys

        print(f"[pdf_vector] 写 DXF 异常: {exc!r}", file=sys.stderr, flush=True)
        return "", "把这份 PDF 写成 DXF 的时候出错了。", {}

    n_cid = sum(1 for t in page.texts if t.cid_broken)
    stats = {"polylines": len(page.polylines), "points": page.points,
             "texts": len(page.texts), "cid_broken": n_cid,
             "page_pt": page.page_pt, "rotation": page.rotation,
             "mm_per_pt": mm_per_pt, "bytes": written.stat().st_size}
    said = (f"已转成 DXF：{written.name}（{len(page.polylines)} 条线 / {page.points:,} 个顶点 / "
            f"{len(page.texts) - n_cid} 条文字）")
    if mm_per_pt:
        said += f"；已按 1 点 = {mm_per_pt:.6g} mm 缩放，图纸单位是毫米。"
    else:
        # 2026-09-28 铁律 12：说清没定比例、单位是什么，不接「请在 CAD 里按一段已知尺寸缩放到位」
        said += "；图上没有定比例，DXF 里 1 个图形单位 = 1 个 PDF 点。"
    if n_cid:
        said += f"　另有 {n_cid} 条文字的字体没带编码表，抽出来是乱码，没有写进图。"
    if page.rotation:
        said += f"　（这一页在 PDF 里是旋转 {page.rotation} 度显示的，已经转正。）"
    return str(written), said, stats
