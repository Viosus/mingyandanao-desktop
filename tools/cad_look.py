"""开发期看图：DWG / DXF → 彩色 PNG + 文字摘要（2026-12-02，手画图转绘的前置工具）。

由来
----
用户：「如果现在claude code没法直接读取CAD或者观察CAD，那么可以先写一个前置的插件。」
写程序画 CAD 的人（Claude Code）得**看得见**两样东西：厂里给的标准模板长什么样、自己画出来的又长什么样。
DXF 是文本、读得出实体，可一张图「像不像」只有画出来才看得出——标注离轮廓多远、字压没压线、虚线看不看得出是虚线。
这个工具把一份图画成 PNG（Claude Code 的 Read 工具能直接看图），再出一份文字摘要，两样对着看。

用法
----
    python tools/cad_look.py <图.dxf|图.dwg> [--out 目录] [--px 2200] [--crop x0,y0,x1,y1]
                             [--compare 另一份图] [--summary-only] [--keep-points]

- 出图是**彩色**的（白纸上白色的线画成黑色），线宽照实体 / 图层的线宽画——看得出哪条是标注、哪条是玻璃；
- `--crop`：只画图纸坐标里这一块（放大看细部，坐标从摘要里抄）；
- `--compare`：两份各画一张，再左右并排拼成一张（模板在左、程序画的在右）；
- 摘要：文件头几个变量、图层、线型、文字样式、标注样式、各层各类实体的个数、范围、每条文字、每条标注（类型、组码 42、
  覆盖字、样式、定义点）、块与块引用、`read_features` 读回来的那几行（本仓读图读不读得回这张图）。

三条规矩
--------
- **只读图纸**：不改原件、不连库、不联网、不碰数据盘。DWG 用本机 CAD 通道转一份到输出目录的 `cache/` 下
  （不走 `service.convert_dwg_to_dxf`——它的缓存在数据盘）。
- **输出只落仓库里的 `build/cad_look/`**（`build/` 不进 git）：这台开发机上从仓库里起的 Python 只能往仓库里写；
  给的 `--out` 不在这个目录下就拒绝。
- 老版 R12 的 DXF 没写代码页时按 GBK 读（厂里那两份 R12 模板的中文就是 GBK 字节）。
"""

from __future__ import annotations

import argparse
import hashlib
import math
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

OUT_ROOT = ROOT / "build" / "cad_look"
#: 页面长边（PDF 点）与四边留白：只是画布大小，出图的像素由 `--px` 定
_LONG_PT = 1400.0
_MARGIN_PT = 24.0
#: 摘要里一类东西最多列这么多条（多了说一句还有几条）
_MAX_ROWS = 400


# ---------------------------------------------------------------- 打开

def _is_dwg(p: Path) -> bool:
    try:
        return p.suffix.lower() == ".dwg" or p.open("rb").read(6).startswith(b"AC10") and p.suffix.lower() != ".dxf"
    except OSError:
        return False


def _dwg_to_dxf(src: Path, out_dir: Path) -> Path:
    """DWG 用本机 CAD 通道转成 DXF，放进输出目录的 cache/（按内容指纹命名，转过的不再转）。"""
    from bll.dwg.channels import auto_channel

    cache = out_dir / "cache"
    cache.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha1(src.read_bytes()).hexdigest()[:16]
    out = cache / f"{key}.dxf"
    if not out.is_file():
        auto_channel().dwg_to_dxf(str(src), str(out))
    return out


def open_doc(src: Path, out_dir: Path):
    """打开一份图。返回 (ezdxf 文档, 实际读的那份 DXF 的路径)。读不了抛异常（这是开发工具，照实抛）。"""
    import ezdxf

    path = _dwg_to_dxf(src, out_dir) if _is_dwg(src) else src
    doc = ezdxf.readfile(str(path))
    if doc.dxfversion <= "AC1009" and not doc.header.get("$DWGCODEPAGE"):
        doc = ezdxf.readfile(str(path), encoding="gbk")
    return doc, path


# ---------------------------------------------------------------- 摘要

def _num(v) -> str:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return str(v)
    if abs(f - round(f)) < 5e-4:
        return str(int(round(f)))
    return f"{f:.3f}".rstrip("0").rstrip(".")


def _pt(p) -> str:
    try:
        return f"({_num(p[0])},{_num(p[1])})"
    except Exception:  # noqa: BLE001 - 取不到坐标就空着
        return "(?)"


def _attr(e, name, default=None):
    try:
        return e.dxf.get(name, default)
    except Exception:  # noqa: BLE001
        return default


def _look(e) -> str:
    """一个实体的层 / 颜色 / 线型 / 线宽（只写不随层的那几样）。"""
    bits = [f"层={_attr(e, 'layer', '0')}"]
    color = _attr(e, "color", 256)
    if color not in (256, None):
        bits.append(f"色={color}")
    ltype = str(_attr(e, "linetype", "BYLAYER") or "BYLAYER")
    if ltype.upper() != "BYLAYER":
        bits.append(f"线型={ltype}")
    lw = _attr(e, "lineweight", -1)
    if lw not in (-1, None):
        bits.append(f"线宽={lw}")
    return " ".join(bits)


def _text_of(e) -> str:
    try:
        if e.dxftype() == "MTEXT":
            return e.plain_text().replace("\n", " / ")
        return str(e.dxf.text or "")
    except Exception:  # noqa: BLE001
        return ""


def _text_row(e) -> str:
    kind = e.dxftype()
    h = _attr(e, "char_height") if kind == "MTEXT" else _attr(e, "height")
    return (f"{kind} 「{_text_of(e)}」 高={_num(h)} 位置={_pt(_attr(e, 'insert', (0, 0)))} "
            f"转角={_num(_attr(e, 'rotation', 0) or 0)} 样式={_attr(e, 'style', '')} {_look(e)}")


_DIM_KINDS = {0: "线性", 1: "对齐", 2: "角度", 3: "直径", 4: "半径", 5: "三点角度", 6: "坐标", 8: "弧长"}


def _dim_row(e, doc) -> str:
    dt = int(_attr(e, "dimtype", 0) or 0)
    kind = "弧长" if e.dxftype() == "ARC_DIMENSION" else _DIM_KINDS.get(dt & 15, str(dt & 15))
    shown = ""
    name = str(_attr(e, "geometry", "") or "")
    if name and name in doc.blocks:
        words = [_text_of(x) for x in doc.blocks[name] if x.dxftype() in ("TEXT", "MTEXT")]
        shown = " 印着=" + "｜".join(w for w in words if w)
    pts = " ".join(f"{k}={_pt(_attr(e, k))}" for k in ("defpoint", "defpoint2", "defpoint3", "defpoint4")
                   if _attr(e, k) is not None)
    return (f"{kind} 42={_num(_attr(e, 'actual_measurement', '无'))} 覆盖字=「{_attr(e, 'text', '')}」{shown} "
            f"样式={_attr(e, 'dimstyle', '')} 转角={_num(_attr(e, 'angle', 0) or 0)} {pts} {_look(e)}")


def _limited(rows: list[str], out: list[str]) -> None:
    for row in rows[:_MAX_ROWS]:
        out.append("  " + row)
    if len(rows) > _MAX_ROWS:
        out.append(f"  ……还有 {len(rows) - _MAX_ROWS} 条")


_DIMSTYLE_KEYS = ("dimtxt", "dimasz", "dimexo", "dimexe", "dimgap", "dimtad", "dimtih", "dimtoh", "dimdec", "dimzin",
                  "dimlfac", "dimscale", "dimclrd", "dimclre", "dimclrt", "dimlwd", "dimlwe", "dimblk", "dimtxsty",
                  "dimdsep", "dimrnd")


def _extents(space):
    from ezdxf import bbox

    try:
        box = bbox.extents(space, fast=True)
    except Exception:  # noqa: BLE001
        return None
    return box if box.has_data else None


def summarize(doc, src: Path, read_path: Path) -> str:
    """一份图的文字摘要（多行）。"""
    msp = doc.modelspace()
    out: list[str] = [f"文件：{src.name}" + ("" if read_path == src else f"（转成 {read_path.name} 读的）")]
    head = doc.header
    out.append("文件头：" + "  ".join(
        f"{k}={head.get(k, '无')}" for k in ("$ACADVER", "$INSUNITS", "$MEASUREMENT", "$LTSCALE", "$DIMSCALE",
                                              "$LWDISPLAY", "$DWGCODEPAGE")))
    box = _extents(msp)
    if box is not None:
        out.append(f"范围：{_pt(box.extmin)} ～ {_pt(box.extmax)}，宽 {_num(box.size.x)} 高 {_num(box.size.y)}")
    kinds = Counter(e.dxftype() for e in msp)
    out.append("模型空间：" + "、".join(f"{k} {n}" for k, n in sorted(kinds.items())) + f"，共 {sum(kinds.values())}")

    out.append("图层：")
    for lay in doc.layers:
        d = lay.dxf
        out.append(f"  {d.name}  色={d.get('color', 7)} 线型={d.get('linetype', 'Continuous')} "
                   f"线宽={d.get('lineweight', -3)}" + ("  关" if lay.is_off() else "") + ("  冻结" if lay.is_frozen() else ""))
    out.append("线型：" + "、".join(
        f"{lt.dxf.name}{list(getattr(lt.pattern_tags, 'compile', lambda: [])() or []) or ''}" for lt in doc.linetypes))
    out.append("文字样式：" + "；".join(
        f"{s.dxf.name}（{s.dxf.get('font', '')}{' + ' + s.dxf.bigfont if s.dxf.get('bigfont') else ''}，"
        f"宽 {_num(s.dxf.get('width', 1))}，高 {_num(s.dxf.get('height', 0))}）" for s in doc.styles))
    out.append("标注样式：")
    for ds in doc.dimstyles:
        vals = "  ".join(f"{k}={_num(ds.dxf.get(k))}" for k in _DIMSTYLE_KEYS if ds.dxf.hasattr(k))
        out.append(f"  {ds.dxf.name}：{vals}")

    per_layer: dict[str, Counter] = {}
    for e in msp:
        per_layer.setdefault(str(_attr(e, "layer", "0")), Counter())[e.dxftype()] += 1
    out.append("各层实体：")
    for name, c in sorted(per_layer.items()):
        out.append(f"  {name}：" + "、".join(f"{k} {n}" for k, n in sorted(c.items())))
    looks = Counter(_look(e) for e in msp if e.dxftype() in ("LINE", "ARC", "CIRCLE", "LWPOLYLINE", "POLYLINE"))
    out.append("线类实体的样子（层 / 色 / 线型 / 线宽）：")
    _limited([f"{n} 个：{k}" for k, n in looks.most_common()], out)

    texts = [_text_row(e) for e in msp if e.dxftype() in ("TEXT", "MTEXT")]
    out.append(f"文字 {len(texts)} 条：")
    _limited(texts, out)
    dims = [_dim_row(e, doc) for e in msp if e.dxftype() in ("DIMENSION", "ARC_DIMENSION")]
    out.append(f"标注 {len(dims)} 条：")
    _limited(dims, out)

    inserts = [e for e in msp if e.dxftype() == "INSERT"]
    out.append(f"块引用 {len(inserts)} 个：")
    rows = []
    for e in inserts:
        name = str(_attr(e, "name", ""))
        inside = ""
        if name in doc.blocks:
            blk = doc.blocks[name]
            c = Counter(x.dxftype() for x in blk)
            words = [_text_of(x) for x in blk if x.dxftype() in ("TEXT", "MTEXT")]
            inside = "、".join(f"{k} {n}" for k, n in sorted(c.items()))
            if words:
                inside += " 字=" + "｜".join(w for w in words if w)
        rows.append(f"{name} 位置={_pt(_attr(e, 'insert', (0, 0)))} 比例={_num(_attr(e, 'xscale', 1))} "
                    f"{_look(e)}：{inside}")
    _limited(rows, out)

    out.append("本仓读图读回来（read_features）：")
    try:
        from bll.dwg.features import read_features

        index = read_features(doc)
        lines = list(index.digest_lines()) if hasattr(index, "digest_lines") else []
        _limited(lines or ["（一片都没读出来）"], out)
    except Exception as exc:  # noqa: BLE001 - 读回只是参考，读不了照实写
        out.append(f"  读不了：{exc!r}")
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------- 出图

def _fit(box):
    from bll.dwg.to_pdf import PageFit

    w, h = max(float(box.size.x), 1e-9), max(float(box.size.y), 1e-9)
    k = (_LONG_PT - 2 * _MARGIN_PT) / max(w, h)
    return PageFit(w * k + 2 * _MARGIN_PT, h * k + 2 * _MARGIN_PT, k,
                   _MARGIN_PT - float(box.extmin.x) * k, _MARGIN_PT - float(box.extmin.y) * k)


def render_png(doc, out_png: Path, *, px: int, crop=None, keep_points: bool = False) -> str:
    """把模型空间画成一张 PNG。返回空串 = 画成了；否则是原因。**会改交进来的这份文档**（换字体、删点）。"""
    from reportlab.pdfgen import canvas as rl_canvas

    from bll import pdfium_guard
    from bll.dwg import to_pdf

    if not keep_points:
        msp = doc.modelspace()
        for e in list(msp.query("POINT")):      # 标注的定义点常落在几十万单位外，会把图挤成一个点
            msp.delete_entity(e)
    player = to_pdf.record_doc(doc, color=True)
    if crop:
        x0, y0, x1, y1 = crop
        player.crop_rect((min(x0, x1), min(y0, y1)), (max(x0, x1), max(y0, y1)), distance=0.05)
    box = player.bbox()
    if not box.has_data:
        return "这一块里一个图元都没有。"
    fit = _fit(box)
    pdf = out_png.with_suffix(".pdf")
    c = rl_canvas.Canvas(str(pdf), pagesize=(fit.width, fit.height))
    to_pdf.paint(c, player, fit)
    c.showPage()
    c.save()

    import pypdfium2 as pdfium

    scale = max(0.2, float(px) / max(fit.width, fit.height))
    with pdfium_guard.held():
        pdoc = pdfium.PdfDocument(str(pdf))
        try:
            page = pdoc[0]
            try:
                img = pdfium_guard.render_pil(page, scale=scale)
            finally:
                page.close()
        finally:
            pdfium_guard.close_quietly(pdoc)
    img.save(str(out_png))
    return ""


def side_by_side(left: Path, right: Path, out_png: Path) -> None:
    """两张图左右并排拼成一张（等高，中间一条灰缝）。"""
    from PIL import Image

    a, b = Image.open(str(left)).convert("RGB"), Image.open(str(right)).convert("RGB")
    h = max(a.height, b.height)

    def fit_h(im):
        if im.height == h:
            return im
        w = max(1, int(math.floor(im.width * h / im.height)))
        return im.resize((w, h))

    a, b = fit_h(a), fit_h(b)
    gap = 12
    sheet = Image.new("RGB", (a.width + gap + b.width, h), (200, 200, 200))
    sheet.paste(a, (0, 0))
    sheet.paste(b, (a.width + gap, 0))
    sheet.save(str(out_png))


# ---------------------------------------------------------------- 入口

def _out_dir(arg: str, src: Path) -> Path:
    stem = "".join(ch if ch.isalnum() or ch in "-_." else "_" for ch in src.stem)[:80] or "图"
    out = Path(arg).resolve() if arg else OUT_ROOT / stem
    try:
        out.relative_to(OUT_ROOT)
    except ValueError:
        raise SystemExit(f"输出目录要在 {OUT_ROOT} 下面：{out}") from None
    out.mkdir(parents=True, exist_ok=True)
    return out


def _crop_of(text: str):
    if not text:
        return None
    parts = [float(x) for x in text.replace("，", ",").split(",")]
    if len(parts) != 4:
        raise SystemExit("--crop 要四个数：x0,y0,x1,y1")
    return tuple(parts)


def look(src: Path, out: Path, *, px: int, crop, summary_only: bool, keep_points: bool, tag: str = "view") -> Path | None:
    """看一份图：写摘要、出图。返回 PNG 的路径（只要摘要 / 没画成时是 None）。"""
    doc, read_path = open_doc(src, out)
    text = summarize(doc, src, read_path)
    (out / f"{tag}.txt").write_text(text, encoding="utf-8")
    print(f"摘要：{out / (tag + '.txt')}")
    if summary_only:
        return None
    png = out / (f"{tag}_crop.png" if crop else f"{tag}.png")
    why = render_png(doc, png, px=px, crop=crop, keep_points=keep_points)
    if why:
        print(f"没画成：{why}")
        return None
    print(f"图：{png}")
    return png


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="DWG / DXF → 彩色 PNG + 文字摘要（开发期看图）")
    ap.add_argument("src")
    ap.add_argument("--out", default="")
    ap.add_argument("--px", type=int, default=2200, help="出图长边的像素")
    ap.add_argument("--crop", default="", help="只画图纸坐标里这一块：x0,y0,x1,y1")
    ap.add_argument("--compare", default="", help="另一份图：两份并排拼成一张")
    ap.add_argument("--summary-only", action="store_true")
    ap.add_argument("--keep-points", action="store_true", help="不删 POINT（缺省删：远处的定义点会把图挤小）")
    args = ap.parse_args(argv)

    src = Path(args.src)
    if not src.is_file():
        print(f"找不到文件：{src}")
        return 2
    out = _out_dir(args.out, src)
    crop = _crop_of(args.crop)
    png = look(src, out, px=args.px, crop=crop, summary_only=args.summary_only, keep_points=args.keep_points)
    if args.compare:
        other = Path(args.compare)
        if not other.is_file():
            print(f"找不到文件：{other}")
            return 2
        png2 = look(other, out, px=args.px, crop=None, summary_only=args.summary_only,
                    keep_points=args.keep_points, tag="other")
        if png and png2:
            both = out / "compare.png"
            side_by_side(png, png2, both)
            print(f"并排：{both}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
