"""图纸 → PDF / 图片（2026-09-17 用户「现在的 dwg 文件没法转 pdf 和图片」）。

用户追问是不是卡在「没有自动裁切分页」——**不是**，这条路整个没写过（全仓只有反方向的
PDF → DXF）。但裁切分页确实是绕不开的那一半，所以这份用例盯的就是「分页定得对不对」
与「说的是不是实话」。

真图实测（`bll/dwg/to_pdf.py` 文件头有留档）：
- `01-玻璃加工图_t3.dwg`：59 个 A4 图框摆在一个模型空间里 → 59 页，每页一张图框；
- `02-玻璃编号图.dwg`：一个布局上 12 个视口 → 12 页，每页一张立面；
- `samples/玻璃编号图.dxf`：既没布局也没图框 → 整张一页（要如实说），或按 A4 平铺 20 页。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

pytest.importorskip("ezdxf")
pytest.importorskip("reportlab")

SAMPLE = ROOT / "samples" / "玻璃编号图.dxf"


def _sample() -> Path:
    if not SAMPLE.is_file():
        pytest.skip("samples/ 不在（真实客户数据，不进 git）")
    return SAMPLE


# ---------------------------------------------------------------- 画得出来

def test_a_drawing_becomes_a_real_pdf(tmp_path) -> None:
    """最基本的一条：图纸真的画成了 PDF，而且纸上有东西。

    **看「画了多少图元」不看「文件出没出来」**——一个只有白纸的 PDF 也是 PDF，
    那正是本仓反复记的那种「假成功」。
    """
    import pypdfium2 as pdfium

    from bll.dwg.to_pdf import render_pdf

    out = tmp_path / "图纸.pdf"
    got = render_pdf(_sample(), out)
    assert got.ok, got.note
    assert out.is_file() and out.stat().st_size > 10_000
    doc = pdfium.PdfDocument(str(out))
    try:
        assert len(doc) == got.pages
        img = doc[0].render(scale=1.0).to_pil().convert("L")
    finally:
        doc.close()
    ink = sum(1 for px in img.getdata() if px < 200) / float(img.width * img.height)
    assert ink > 0.002, f"纸上几乎没有东西（着墨率 {ink:.4%}），这是一张空白页"


def test_every_page_gets_a_bookmark_with_the_sheet_title(tmp_path) -> None:
    """「每一张图的编号和信息对应上」在 PDF 这一侧 = 左栏书签按小图标题跳页（2026-09-21）。"""
    import ezdxf
    import pypdfium2 as pdfium

    from bll.dwg.to_pdf import render_pdf

    doc = ezdxf.new(setup=True)
    blk = doc.blocks.new(name="JGTK-A4")
    blk.add_lwpolyline([(0, 0), (297, 0), (297, 210), (0, 210), (0, 0)])
    for tag in ("图号", "图名", "比例"):
        blk.add_attdef(tag=tag, insert=(1, 1), height=2.0)
    msp = doc.modelspace()
    for i, no in enumerate(("BLJG-101", "BLJG-102J", "BLJG-103J")):
        ins = msp.add_blockref("JGTK-A4", (i * 1485.0, 0), dxfattribs={"xscale": 5.0, "yscale": 5.0})
        ins.add_auto_attribs({"图号": no, "图名": "幕墙玻璃加工图", "比例": "1:5"})
        msp.add_line((i * 1485.0 + 100, 100), (i * 1485.0 + 900, 800))
    src = tmp_path / "三张.dxf"
    doc.saveas(str(src))

    out = tmp_path / "三张.pdf"
    got = render_pdf(src, out)
    assert got.ok and got.pages == 3 and got.mode == "sheet"
    pdf = pdfium.PdfDocument(str(out))
    try:
        toc = list(pdf.get_toc())
        # pypdfium2 5.x 给的是 PdfBookmark（get_title / get_dest），4.x 是带 title / page_index 的元组
        titles = [b.get_title() if hasattr(b, "get_title") else b.title for b in toc]
        pages = [(b.get_dest().get_index() if hasattr(b, "get_dest") else b.page_index) for b in toc]
    finally:
        pdf.close()
    assert len(toc) == 3
    assert titles == [f"{i}. {no} 幕墙玻璃加工图"
                      for i, no in enumerate(("BLJG-101", "BLJG-102J", "BLJG-103J"), 1)]
    assert pages == [0, 1, 2]


def test_images_come_out_one_per_page(tmp_path) -> None:
    from bll.dwg.to_pdf import render_images

    got = render_images(_sample(), tmp_path, dpi=72, stem="图")
    assert got.ok, got.note
    assert len(got.images) == got.pages >= 1
    assert all(Path(p).is_file() for p in got.images)


# ---------------------------------------------------------------- 分页定得对

def test_no_frames_means_one_page_and_it_says_so(tmp_path) -> None:
    """这份样例既没有图纸空间布局、也切不出图框——整张排一页是对的，
    **但必须说出来**：人拿到一张挤在 A4 上的总图，得知道这不是图本来的样子（铁律 3）。"""
    from bll.dwg.to_pdf import render_pdf

    got = render_pdf(_sample(), tmp_path / "一页.pdf")
    assert got.ok and got.mode == "whole" and got.pages == 1
    assert any("整张排成了一页" in f for f in got.flags), got.flags
    # 2026-09-28 铁律 12：只说结果与原因，不再接「要看清就把分页方式改成…」那半句
    assert not any("改成" in f for f in got.flags), got.flags


def test_tiling_cuts_the_drawing_into_readable_pages(tmp_path) -> None:
    """按 A4 平铺：**所有页共用一个比例**，拼起来才对得上；行列数要说清楚。

    这份样例实测 17700×162205 图纸单位、字高中位 106.5，按 1.8 毫米算下来是 10 行 2 列。
    """
    from bll.dwg.to_pdf import render_pdf

    got = render_pdf(_sample(), tmp_path / "平铺.pdf", mode="tile")
    assert got.ok and got.mode == "tile"
    assert got.pages > 1, "长条图挤成一页就是看不清，平铺至少要切成几页"
    assert got.titles[0] == "第 1 行 第 1 列"
    assert any("同一个比例" in f for f in got.flags), got.flags


def test_page_count_over_the_limit_is_refused_not_truncated(tmp_path, monkeypatch) -> None:
    """**超上限拒绝，不截断**（同矢量 PDF 转 CAD 那条）：出一半的图纸和完整的图纸
    从外观上分不出来，比不出更危险。"""
    import bll.dwg.to_pdf as mod

    monkeypatch.setattr(mod, "_limit", lambda name, fallback: 1 if name == "max_pages" else fallback)
    got = mod.render_pdf(_sample(), tmp_path / "超了.pdf", mode="tile")
    # 平铺会为了不超页数回缩比例（如实说一句），而不是少切几页
    assert got.ok
    assert any("回缩" in f for f in got.flags), got.flags


# ---------------------------------------------------------------- 中文画得出来

def test_cad_fonts_are_mapped_to_a_system_chinese_font() -> None:
    """图纸用的是 CAD 自带的 SHX 字库（gbcbig.shx 这类），本机不会有；
    不换成系统中文字体的话 ezdxf 退回 arial.ttf，**图上每个汉字都印成空心方框**
    （2026-09-17 在真实加工图上实见：技术要求、图签、项目名称全是方框）。"""
    import ezdxf

    from bll.dwg.to_pdf import _cjk_font_file, _use_cjk_fonts       # noqa: PLC2701

    if not _cjk_font_file():
        pytest.skip("这台机器没有中文字体")
    doc = ezdxf.new()
    doc.styles.add("土", font="gbenor.shx")
    used = _use_cjk_fonts(doc)
    assert used, "应该找得到一个中文字体"
    assert doc.styles.get("土").dxf.font == used, "每个文字样式都要指到中文字体上"

    from ezdxf.fonts import fonts

    face = fonts.font_manager.get_font_face("gbcbig.shx")
    assert face.filename == used, "CAD 的中文字库要映射到系统字体"


def test_no_chinese_font_is_said_out_loud(tmp_path, monkeypatch) -> None:
    """找不到中文字体时**如实说一句**，别让人拿到一份满是方框的图纸还不知道为什么。"""
    import bll.dwg.to_pdf as mod

    monkeypatch.setattr(mod, "_cjk_font_file", lambda: "")
    got = mod.render_pdf(_sample(), tmp_path / "无字体.pdf")
    assert any("中文字体" in f and "方框" in f for f in got.flags), got.flags


# ---------------------------------------------------------------- 说人话

def test_a_missing_file_says_so_in_chinese(tmp_path) -> None:
    from bll.dwg.to_pdf import render_pdf

    got = render_pdf(tmp_path / "没有这份.dxf", tmp_path / "out.pdf")
    assert not got.ok
    assert "找不到文件" in got.note
    assert "Traceback" not in got.note and "Error" not in got.note   # 铁律 6


def test_a_broken_drawing_does_not_raise(tmp_path) -> None:
    """读不出来要回中文原因，**不抛**——格式页那条线上抛异常就是「点了没反应」。"""
    from bll.dwg.to_pdf import render_pdf

    bad = tmp_path / "坏图.dxf"
    bad.write_text("这不是一份 DXF", encoding="utf-8")
    got = render_pdf(bad, tmp_path / "out.pdf")
    assert not got.ok and got.note
    assert "打不开" in got.note or "读不了" in got.note


def test_no_channel_cause_is_said_once_not_twice(tmp_path, monkeypatch) -> None:
    """2026-09-28：通道不通时，异常本身已经说了「本机还没有可用的 CAD 通道」，
    后面再接 channel_hint() 那一句就是同一个原因在屏幕上念两遍。只在补得出新东西时才接。"""
    import bll.dwg.service as svc
    from bll.dwg.channels import _NO_CHANNEL_HINT, DwgChannelError
    from bll.dwg.to_pdf import render_pdf

    src = tmp_path / "图.dwg"
    src.write_bytes(b"AC1027" + b"\0" * 32)

    def _no_channel(*_a, **_k):
        raise DwgChannelError(f"{_NO_CHANNEL_HINT}\n转换器通道：没找到\nCAD 通道：没装")

    monkeypatch.setattr(svc, "convert_dwg_to_dxf", _no_channel)
    monkeypatch.setattr(svc, "channel_status", lambda: {"ok": False, "why": "没装"})
    got = render_pdf(src, tmp_path / "out.pdf")
    assert not got.ok
    assert got.note.count("本机还没有可用的 CAD 通道") == 1, got.note
    assert "设置页" not in got.note


def test_channel_up_still_says_it_is_not_the_channel(tmp_path, monkeypatch) -> None:
    """通道是通的、只是这份图转不出来：那句「不是通道没配」照接——它补的是异常里没有的东西。"""
    import bll.dwg.service as svc
    from bll.dwg.channels import DwgChannelError
    from bll.dwg.to_pdf import render_pdf

    src = tmp_path / "图.dwg"
    src.write_bytes(b"AC1027" + b"\0" * 32)

    def _half(*_a, **_k):
        raise DwgChannelError("转出来的 DXF 不完整（文件没有结尾），转换可能中途失败了。")

    monkeypatch.setattr(svc, "convert_dwg_to_dxf", _half)
    monkeypatch.setattr(svc, "channel_status", lambda: {"ok": True})
    got = render_pdf(src, tmp_path / "out.pdf")
    assert not got.ok
    assert "不完整" in got.note and "不是通道没配" in got.note, got.note
    assert got.note.count("转换器本身是通的") == 1


def test_the_fallback_font_is_switched_even_when_the_font_manager_cannot_map_names(monkeypatch) -> None:
    """ezdxf 1.1.x（Win7 那套）的字体管理器没有 `add_synonyms`。原先「映射」与「换兜底字体」写在同一个 try 里，
    前一句一抛兜底也没换上：SHX 字库与本机没装的字体全落到 ezdxf 自己挑的兜底上，那台电脑上它没有中文就是一图方框
    （2026-12-02 在 Python 3.8 + ezdxf 1.1.4 上跑全套测试照出来的）。兜底要单独换，映射有就做。"""
    import ezdxf
    from ezdxf.fonts import fonts

    from bll.dwg import to_pdf

    if not to_pdf._cjk_font_file():                               # noqa: SLF001
        pytest.skip("这台机器没有中文字体")

    real = fonts.font_manager

    class OldManager:
        """只有兜底那一格、没有 add_synonyms 的字体管理器（1.1.x 的样子）；本机有没有某个字体照真的那一个答。"""

        _fallback_font_name = "arial.ttf"

        def has_font(self, name):
            return real.has_font(name)

    old = OldManager()
    monkeypatch.setattr(fonts, "font_manager", old)
    doc = ezdxf.new()
    doc.styles.add("土", font="gbenor.shx")
    used = to_pdf._use_cjk_fonts(doc)                             # noqa: SLF001
    assert used and old._fallback_font_name == used, "兜底字体要换成中文字体"   # noqa: SLF001
    assert doc.styles.get("土").dxf.font == used
