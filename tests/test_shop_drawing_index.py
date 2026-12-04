# -*- coding: utf-8 -*-
"""车间草稿本：一份图纸读成页索引、只出点名的那几页（2026-12-02）。

盯的是三件「错了不会报错、只会给错图」的事：
- **索引的页序 = `to_pdf` 出 PDF 的页序**：索引照同一个 `to_pdf._pages_of` 编页号，`render_pdf(only=…)` 只画点名的页；
  这里拿整份出的 PDF 与只出一页的 PDF 逐页比像素，再让 `drawing_pages` 在对不上时一页都不出。
- **玻璃落在哪一页**：`Piece.sheets` 记的是小图标题，两张小图同名时要靠位置分开。
- **读不出不抛、不缓存**：这台电脑没配 CAD 通道、按了停止都是一时的，记下来就成了永远读不出。

图纸是用 ezdxf 现造的（`samples/` 下的真图纸要 ODA 转换器，测试不依赖）；图框块照 `tests/test_dwg_sheets.py` 的造法，
块属性件照 `tests/test_dwg_pieces.py`。
"""

from __future__ import annotations

import hashlib
import io
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

ezdxf = pytest.importorskip("ezdxf")
pytest.importorskip("reportlab")
pytest.importorskip("pypdfium2")

from bll.shop import config as shop_config  # noqa: E402
from bll.shop import drawing_index as dx  # noqa: E402
from bll.shop import drawing_pages, match, model, pages, refs  # noqa: E402
from bll.shop import manifest as mf  # noqa: E402
from tests import pdfium_samples as S  # noqa: E402
from tests.test_pdfium_guard_audit import _check, audit  # noqa: E402,F401 - 借那道运行时守门

SHA = "ab" * 32
#: 出图快一点：72 dpi、最长边 1024
CONF = shop_config.settings({"render": {"drawing_dpi": 72, "max_px": 1024}})
FRAMES = (("BLJG-101", "幕墙玻璃加工图"), ("BLJG-102", "幕墙玻璃加工图"), ("BLJG-102", "幕墙玻璃加工图"),
          ("FKJG-106J", "玻璃副框加工图"))
STEP = 297.0 * 5.0          # 图框严格共边：列距 = 框宽


def _outline(space, x: float, y: float, w: float, h: float, label: str) -> None:
    """一片玻璃：闭合轮廓 + 里面一条编号文字。"""
    space.add_lwpolyline([(x, y), (x + w, y), (x + w, y + h), (x, y + h)], close=True)
    space.add_text(label, dxfattribs={"height": 40}).set_placement((x + w / 3, y + h / 2))


def _frames_dxf(tmp_path: Path, name: str = "加工图.dxf") -> Path:
    """四张 A4 图幅摆在模型空间里（第 2、3 张图号图名一模一样），第 2、3 张里各有一片玻璃；
    图框外面另有一个编号块 BL-105，写着加工图号 BLJG-101。"""
    doc = ezdxf.new(setup=True)
    blk = doc.blocks.new(name="JGTK-A4")
    blk.add_lwpolyline([(0, 0), (297, 0), (297, 210), (0, 210), (0, 0)])
    for tag in ("图号", "图名", "比例"):
        blk.add_attdef(tag=tag, insert=(1, 1), height=2.0)
    piece = doc.blocks.new(name="PIECE")
    piece.add_lwpolyline([(0, 0), (800, 0), (800, 1200), (0, 1200)], close=True)
    for tag in ("BH", "JGTH"):
        piece.add_attdef(tag, insert=(100, 100), height=60)
    msp = doc.modelspace()
    for i, (no, title) in enumerate(FRAMES):
        ins = msp.add_blockref("JGTK-A4", (i * STEP, 0), dxfattribs={"xscale": 5.0, "yscale": 5.0})
        ins.add_auto_attribs({"图号": no, "图名": title, "比例": "1:5"})
        for k in range(i + 1):          # 每一页画得不一样：第 n 页 n 条斜线
            msp.add_line((i * STEP + 80 + 90 * k, 80), (i * STEP + 500 + 90 * k, 950))
    _outline(msp, 1 * STEP + 700, 200, 600, 500, "BL-205")
    _outline(msp, 2 * STEP + 700, 200, 600, 500, "BL-306")
    ins = msp.add_blockref("PIECE", (0, -5000))
    ins.add_auto_attribs({"BH": "BL-105", "JGTH": "BLJG-101 / FKJG-106J"})
    src = tmp_path / name
    doc.saveas(str(src))
    return src


def _png_of(pdf_path: Path, page_index: int) -> bytes:
    """一份 PDF 的一页渲成 PNG 字节（测试自己读产物：开、渲、关都在锁里，不给那道守门留尾巴）。"""
    import pypdfium2 as pdfium

    from bll import pdfium_guard

    with pdfium_guard.held():
        doc = pdfium.PdfDocument(str(pdf_path))
        try:
            page = doc[page_index]
            try:
                image = pdfium_guard.render_pil(page, scale=1.0)
            finally:
                page.close()
        finally:
            doc.close()
    buf = io.BytesIO()
    image.convert("RGB").save(buf, format="PNG")
    return buf.getvalue()


def _page_count(pdf_path: Path) -> int:
    import pypdfium2 as pdfium

    from bll import pdfium_guard

    with pdfium_guard.held():
        doc = pdfium.PdfDocument(str(pdf_path))
        try:
            return len(doc)
        finally:
            doc.close()


# ---------------------------------------------------------------- DWG / DXF：按小图分页

def test_a_framed_drawing_becomes_one_page_per_sheet(tmp_path) -> None:
    src = _frames_dxf(tmp_path)
    idx = dx.index_file(src, file_id=3, sha=SHA, name="加工图.dxf")
    assert idx.ok and idx.kind == dx.KIND_DWG and idx.mode == dx.MODE_SHEET, idx.said
    assert (idx.file_id, idx.sha, idx.name) == (3, SHA, "加工图.dxf")
    assert [p.page_no for p in idx.pages] == [1, 2, 3, 4]
    assert [p.ref for p in idx.pages] == [refs.norm(no) for no, _t in FRAMES]
    assert [p.title for p in idx.pages] == [f"{no} {t}" for no, t in FRAMES]
    assert [p.name for p in idx.pages] == [t for _no, t in FRAMES]
    assert idx.page_key(4) == model.drawing_page_key(SHA, 4)
    assert all(not p.tokens for p in idx.pages), "图纸页不记词：那是给 PDF 用的"


def test_glass_lands_on_the_right_sheet_even_when_two_sheets_share_a_title(tmp_path) -> None:
    """`Piece.sheets` 记的是小图的标题。第 2、3 张图号图名一模一样——靠这一片在图上的位置分开，不许两张都算、也不许都落到第 2 张。"""
    idx = dx.index_file(_frames_dxf(tmp_path), file_id=3, sha=SHA, name="加工图.dxf")
    assert [p.glass_nos for p in idx.pages] == [[], ["BL-205"], ["BL-306"], []]
    assert all(not p.glass_refs for p in idx.pages), "这两片图上没写加工图号"
    assert idx.glass_refs == {"BL-105": "BLJG-101/FKJG-106J"}, "框外那一片一张小图都不落，它的加工图号照样记着（几张用「/」接）"


def test_the_cache_is_hit_by_sha_and_takes_the_new_name_and_file_id(tmp_path, monkeypatch) -> None:
    src = _frames_dxf(tmp_path)
    first = dx.index_file(src, file_id=3, sha=SHA, name="加工图.dxf")
    assert first.ok and dx._cache_file(SHA).is_file()                     # noqa: SLF001

    import bll.dwg.service as svc

    def _boom(*_a, **_k):
        raise AssertionError("命中缓存不该再读图")

    monkeypatch.setattr(svc, "open_drawing_full", _boom)
    again = dx.index_file(src, file_id=8, sha=SHA.upper(), name="同一份换了名字.dxf")
    assert again.to_dict() == {**first.to_dict(), "file_id": 8, "name": "同一份换了名字.dxf"}
    dx.forget(SHA)
    assert not dx._cache_file(SHA).exists()                               # noqa: SLF001


def test_without_a_sha_the_content_hash_is_used(tmp_path) -> None:
    src = _frames_dxf(tmp_path)
    idx = dx.index_file(src, file_id=None, sha="", name="")
    assert idx.ok and idx.sha == hashlib.sha256(src.read_bytes()).hexdigest()
    assert idx.name == src.name and idx.file_id == 0


# ---------------------------------------------------------------- 页序：索引 = to_pdf

def test_only_draws_just_the_named_pages_in_the_order_of_the_index(tmp_path) -> None:
    from bll.dwg.to_pdf import render_pdf

    src = _frames_dxf(tmp_path)
    idx = dx.index_file(src, file_id=3, sha=SHA, name="加工图.dxf")

    whole = render_pdf(src, tmp_path / "全部.pdf")
    assert whole.ok and whole.mode == "sheet" and whole.pages == 4
    assert whole.titles == [p.title for p in idx.pages], "索引的页序就是 to_pdf 的页序"
    assert whole.page_nos == [] and whole.page_total == 0, "不给 only：老行为一个字不变"

    some = render_pdf(src, tmp_path / "两页.pdf", only=[4, 1, 4])
    assert some.ok and some.pages == 2 and some.page_nos == [1, 4] and some.page_total == 4
    assert some.titles == [idx.pages[0].title, idx.pages[3].title]
    assert _page_count(tmp_path / "两页.pdf") == 2

    full = [_png_of(tmp_path / "全部.pdf", i) for i in range(4)]
    assert len(set(full)) == 4, "四页画得各不一样，才比得出拿错了页"
    assert _png_of(tmp_path / "两页.pdf", 0) == full[0] and _png_of(tmp_path / "两页.pdf", 1) == full[3]
    for n in (2, 3):        # 同名的两张小图也各是各的
        one = render_pdf(src, tmp_path / f"第{n}页.pdf", only={n})
        assert one.ok and one.page_nos == [n] and one.titles == [idx.pages[n - 1].title]
        assert _png_of(tmp_path / f"第{n}页.pdf", 0) == full[n - 1]


def test_only_refuses_pages_that_do_not_exist_and_tiling(tmp_path) -> None:
    from bll.dwg.to_pdf import render_pdf

    src = _frames_dxf(tmp_path)
    got = render_pdf(src, tmp_path / "没有.pdf", only={2, 9})
    assert not got.ok and "一共 4 页" in got.note and "第 9 页" in got.note
    assert not (tmp_path / "没有.pdf").exists(), "点了没有的页：不出，不悄悄少一页"
    assert not render_pdf(src, tmp_path / "空.pdf", only=[]).ok
    tiled = render_pdf(src, tmp_path / "平铺.pdf", mode="tile", only={1})
    assert not tiled.ok and "平铺" in tiled.note


def test_the_page_limit_counts_only_the_pages_drawn(tmp_path, monkeypatch) -> None:
    import bll.dwg.to_pdf as mod

    monkeypatch.setattr(mod, "_limit", lambda name, fallback: 2 if name == "max_pages" else fallback)
    src = _frames_dxf(tmp_path)
    assert not mod.render_pdf(src, tmp_path / "全部.pdf").ok, "整份 4 页超了上限 2 页：照旧拒绝"
    got = mod.render_pdf(src, tmp_path / "两页.pdf", only={1, 4})
    assert got.ok and got.pages == 2, got.note


# ---------------------------------------------------------------- 出页图

def test_render_pages_gives_png_pages_addressed_by_content(tmp_path) -> None:
    src = _frames_dxf(tmp_path)
    idx = dx.index_file(src, file_id=3, sha=SHA, name="加工图.dxf")
    said_progress: list = []
    outs, said = drawing_pages.render_pages(src, idx, [4, 1], conf=CONF, progress=said_progress.append)
    assert sorted(outs) == [1, 4], said
    for n, out in outs.items():
        assert out.page_no == n and pages.valid_sha(out.sha)
        path = pages.local_path(out.sha)
        assert path is not None and path.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
        assert pages.sha_of(path.read_bytes()) == out.sha
        assert max(out.px) <= 1024 and out.px == (842, 596) and (out.w, out.h) == (841.89, 595.28)
    assert outs[1].sha != outs[4].sha
    assert any("正在出图纸页" in s for s in said_progress)
    again, _said = drawing_pages.render_pages(src, idx, [1], conf=CONF)
    assert again[1].sha == outs[1].sha, "同一页再出一遍是同一张图（内容寻址，不重复存）"
    from bll.config import data_path

    tmp = data_path("cache", "shop", "tmp")
    assert not tmp.exists() or not list(tmp.iterdir()), "临时 PDF 用完就删"


def test_a_stale_index_renders_nothing_and_is_forgotten(tmp_path) -> None:
    """索引编页号之后读法 / 配置变了（这里把记着的分页改掉来装）：对不上就一页都不出，那份缓存丢掉、下一次重读。"""
    src = _frames_dxf(tmp_path)
    idx = dx.index_file(src, file_id=3, sha=SHA, name="加工图.dxf")
    for stale in (dx.DrawingIndex.from_dict({**idx.to_dict(), "mode": "layout"}),
                  dx.DrawingIndex.from_dict({**idx.to_dict(), "pages": idx.to_dict()["pages"][:3]}),
                  dx.DrawingIndex.from_dict({**idx.to_dict(), "pages": list(reversed(idx.to_dict()["pages"]))})):
        dx.index_file(src, file_id=3, sha=SHA, name="加工图.dxf")
        assert dx._cache_file(SHA).is_file()                              # noqa: SLF001
        for i, page in enumerate(stale.pages, start=1):
            page.page_no = i
        outs, said = drawing_pages.render_pages(src, stale, [1], conf=CONF)
        assert outs == {} and said == drawing_pages.PLAN_CHANGED
        assert not dx._cache_file(SHA).exists()                           # noqa: SLF001


def test_render_pages_says_why_and_never_raises(tmp_path) -> None:
    src = _frames_dxf(tmp_path)
    idx = dx.index_file(src, file_id=3, sha=SHA, name="加工图.dxf")
    assert drawing_pages.render_pages(src, idx, [], conf=CONF) == ({}, "")
    outs, said = drawing_pages.render_pages(src, idx, [2, 7], conf=CONF)
    assert outs == {} and "一共 4 页" in said and "第 7 页" in said
    outs, said = drawing_pages.render_pages(tmp_path / "搬走了.dxf", idx, [1], conf=CONF)
    assert outs == {} and "找不到文件" in said
    failed = dx.DrawingIndex(file_id=1, sha=SHA, name="坏的.dwg", kind=dx.KIND_DWG, ok=False, said="本机还没有可用的 CAD 通道。")
    assert drawing_pages.render_pages(src, failed, [1], conf=CONF) == ({}, "本机还没有可用的 CAD 通道。")


def test_stopping_leaves_no_page_images_behind(tmp_path) -> None:
    src = _frames_dxf(tmp_path)
    idx = dx.index_file(src, file_id=3, sha=SHA, name="加工图.dxf")
    seen: list = []

    def stop_after_first_page() -> bool:
        return any("正在出图纸页：第 1" in s for s in seen)

    outs, said = drawing_pages.render_pages(src, idx, [1, 2, 3], conf=CONF, should_stop=stop_after_first_page,
                                            progress=seen.append)
    assert outs == {} and said == drawing_pages.STOPPED
    assert not pages.local_dir().exists() or not list(pages.local_dir().rglob("*.png")), "停下来一张页图都不留"
    from bll.config import data_path

    tmp = data_path("cache", "shop", "tmp")
    assert not tmp.exists() or not list(tmp.iterdir())
    assert drawing_pages.render_pages(src, idx, [1], conf=CONF, should_stop=lambda: True) == ({}, drawing_pages.STOPPED)


# ---------------------------------------------------------------- 切不出小图的图纸

def test_a_drawing_without_frames_is_one_page_named_after_the_file(tmp_path) -> None:
    doc = ezdxf.new(setup=True)
    msp = doc.modelspace()
    _outline(msp, 0, 0, 1736, 4653.8, "BL-101")
    _outline(msp, 3000, 0, 1971, 4653.8, "BL-105")
    src = tmp_path / "立面.dxf"
    doc.saveas(str(src))
    idx = dx.index_file(src, file_id=4, sha="cd" * 32, name="02-北立面.dxf")
    assert idx.ok and idx.mode == dx.MODE_WHOLE and len(idx.pages) == 1, idx.said
    assert idx.pages[0].title == "02-北立面" and idx.pages[0].ref == ""
    assert idx.pages[0].glass_nos == ["BL-101", "BL-105"]
    again = dx.index_file(src, file_id=4, sha="cd" * 32, name="改了名的立面.dxf")
    assert again.pages[0].title == "改了名的立面", "整张一页的页名照这一次给的文件名"
    outs, said = drawing_pages.render_pages(src, again, [1], conf=CONF)
    assert sorted(outs) == [1], said
    assert "整张排成了一页" in said, "出图时要说的事照 to_pdf 的原话交回来"


def test_a_drawing_with_paper_layouts_is_one_page_per_layout(tmp_path) -> None:
    doc = ezdxf.new(setup=True)
    for name, label in (("布局甲", "BL-201"), ("布局乙", "BL-202")):
        _outline(doc.layouts.new(name), 0, 0, 1200, 2400, label)
    src = tmp_path / "布局.dxf"
    doc.saveas(str(src))
    idx = dx.index_file(src, file_id=5, sha="ef" * 32, name="布局.dxf")
    assert idx.ok and idx.mode == "layout", idx.said
    assert {p.title: p.glass_nos for p in idx.pages} == {"布局甲": ["BL-201"], "布局乙": ["BL-202"]}
    n = next(p.page_no for p in idx.pages if p.title == "布局乙")
    outs, said = drawing_pages.render_pages(src, idx, [n], conf=CONF)
    assert sorted(outs) == [n], said


def test_a_numbering_drawing_is_one_page_per_viewport_with_its_glass(tmp_path) -> None:
    """编号图那种形态（照真实 02-玻璃编号图）：图纸空间布局上两个视口各一张立面，玻璃是带 BH / JGTH 属性的块。
    一个视口一页，页上是落在这个视口里的那几片，每片带着它的加工图号。"""
    doc = ezdxf.new(setup=True)
    blk = doc.blocks.new(name="PIECE")
    blk.add_lwpolyline([(0, 0), (1971, 0), (1971, 4653.8), (0, 4653.8)], close=True)
    for tag in ("BH", "JGTH"):
        blk.add_attdef(tag, insert=(100, 100), height=100)
    lay = doc.layouts.new("玻璃编号")
    lay.add_viewport(center=(20000, 5000), size=(50000, 20000), view_center_point=(20000, 5000), view_height=20000)
    lay.add_viewport(center=(5000, 3000), size=(10000, 6000), view_center_point=(5000, 3000), view_height=6000)
    lay.add_viewport(center=(30000, 3000), size=(10000, 6000), view_center_point=(30000, 3000), view_height=6000)
    for x, bh, jgth in ((1000, "BL-105", "BLJG-101"), (3500, "BL-105", "BLJG-101"), (26000, "BL-101", "BLJG-102J")):
        lay.add_blockref("PIECE", (x, 500)).add_auto_attribs({"BH": bh, "JGTH": jgth})
    src = tmp_path / "编号图.dxf"
    doc.saveas(str(src))

    idx = dx.index_file(src, file_id=2, sha="bc" * 32, name="02-玻璃编号图.dxf")
    assert idx.ok and idx.mode == dx.MODE_SHEET and len(idx.pages) == 2, idx.said
    assert [p.glass_nos for p in idx.pages] == [["BL-105"], ["BL-101"]], "套着全部的伪视口不算一页"
    assert [p.glass_refs for p in idx.pages] == [{"BL-105": "BLJG-101"}, {"BL-101": "BLJG-102J"}]
    assert idx.glass_refs == {"BL-101": "BLJG-102J", "BL-105": "BLJG-101"}
    assert all(p.ref == "" for p in idx.pages), "视口没有图框图号：这两页只能经玻璃编号对上"
    outs, said = drawing_pages.render_pages(src, idx, [2], conf=CONF)
    assert sorted(outs) == [2], said


# ---------------------------------------------------------------- 读不出：说原因、不缓存

def test_an_unreadable_drawing_says_why_and_is_not_cached(tmp_path, monkeypatch) -> None:
    import bll.dwg.service as svc
    from bll.dwg.channels import DwgChannelError

    calls: list = []

    def _no_channel(*_a, **_k):
        calls.append(1)
        raise DwgChannelError("本机还没有可用的 CAD 通道。")

    monkeypatch.setattr(svc, "convert_dwg_to_dxf", _no_channel)
    src = tmp_path / "图.dwg"
    src.write_bytes(b"AC1027" + b"\0" * 64)
    for _ in range(2):
        idx = dx.index_file(src, file_id=6, sha="12" * 32, name="客户的图.dwg")
        assert not idx.ok and idx.kind == dx.KIND_DWG and idx.pages == []
        assert "CAD 通道" in idx.said and "Error" not in idx.said
    assert len(calls) == 2, "读不出多半是一时的（通道没配）：不记进缓存，下一次照样再读"
    assert not dx._cache_file("12" * 32).exists()                         # noqa: SLF001

    broken = tmp_path / "坏图.dxf"
    broken.write_text("  0\nSECTION\n  2\nHEADER\n这后面不是 DXF\n", encoding="utf-8")
    idx = dx.index_file(broken, file_id=7, sha="34" * 32, name="坏图.dxf")
    assert not idx.ok and idx.said and "Traceback" not in idx.said


def test_other_files_and_missing_files(tmp_path) -> None:
    note = tmp_path / "说明.txt"
    note.write_text("这一单的玻璃都要精磨边", encoding="utf-8")
    idx = dx.index_file(note, file_id=8, sha="56" * 32, name="说明.txt")
    assert (idx.ok, idx.kind, idx.said) == (False, dx.KIND_OTHER, dx.NOT_A_DRAWING)
    gone = dx.index_file(tmp_path / "没有.dwg", file_id=9, sha="78" * 32, name="没有.dwg")
    assert not gone.ok and "找不到文件" in gone.said


def test_stopping_the_read_is_not_cached(tmp_path) -> None:
    src = _frames_dxf(tmp_path)
    idx = dx.index_file(src, file_id=3, sha=SHA, name="加工图.dxf", should_stop=lambda: True)
    assert not idx.ok and idx.said == dx.STOPPED and idx.pages == []
    assert not dx._cache_file(SHA).exists()                               # noqa: SLF001


# ---------------------------------------------------------------- PDF 与图片

def _drawing_pdf(path: Path) -> Path:
    from reportlab.pdfgen import canvas

    c = canvas.Canvas(str(path))
    c.drawString(72, 760, "DRAWING NO: BLJG-201  SCALE 1:5  A3")
    c.drawString(72, 740, "W 1736 H 4653.8 QTY 8  bl-105")
    c.showPage()
    c.drawString(72, 760, "FKJG-106J/FKJG-107J (BLJG-2010)")
    c.showPage()
    c.drawString(72, 760, "NOTES ONLY 2026")
    c.showPage()
    c.save()
    return path


def test_page_tokens_are_whole_code_words() -> None:
    got = dx.page_tokens("图号：ＢＬＪＧ－２０１ 幕墙玻璃加工图 飞边FKJG-106J  bl-105 1736×4653.8 A3 Low-E 2026-09-14 BLJG-201")
    assert got == ["BLJG-201", "FKJG-106J", "BL-105"], "全角折半角、大写；纯数字、太短的、没有数字的不收；不重"


def test_a_text_pdf_is_indexed_page_by_page_with_its_words(tmp_path) -> None:
    src = _drawing_pdf(tmp_path / "加工图.pdf")
    idx = dx.index_file(src, file_id=10, sha="9a" * 32, name="客户加工图.pdf")
    assert idx.ok and idx.kind == dx.KIND_PDF and idx.mode == "", idx.said
    assert [p.title for p in idx.pages] == ["客户加工图 第 1 页", "客户加工图 第 2 页", "客户加工图 第 3 页"]
    assert idx.pages[0].tokens == ["BLJG-201", "BL-105"]
    assert idx.pages[1].tokens == ["FKJG-106J", "FKJG-107J", "BLJG-2010"]
    assert idx.pages[2].tokens == []
    assert all(not p.ref and not p.glass_nos for p in idx.pages)

    outs, said = drawing_pages.render_pages(src, idx, [2], conf=CONF)
    assert sorted(outs) == [2] and said == ""
    assert (outs[2].w, outs[2].h) == (595.28, 841.89) and outs[2].px == (596, 842)
    assert pages.local_path(outs[2].sha) is not None


def test_a_scanned_pdf_counts_as_pictures(tmp_path) -> None:
    src = S.scan_pdf(tmp_path / "扫描件.pdf", pages=2)
    idx = dx.index_file(src, file_id=11, sha="9b" * 32, name="扫描件.pdf")
    assert idx.ok and idx.kind == dx.KIND_IMAGE and len(idx.pages) == 2, idx.said
    assert all(not p.tokens for p in idx.pages), "扫描件上的字不拿来对图"
    outs, said = drawing_pages.render_pages(src, idx, [2], conf=CONF)
    assert sorted(outs) == [2], said


def test_a_vector_drawing_pdf_is_a_pdf(tmp_path) -> None:
    src = S.vector_pdf(tmp_path / "图纸.pdf", paths=900, segs=6)
    idx = dx.index_file(src, file_id=12, sha="9c" * 32, name="图纸.pdf")
    assert idx.ok and idx.kind == dx.KIND_PDF and len(idx.pages) == 1 and idx.pages[0].title == "图纸", idx.said


def test_a_picture_is_one_page_and_is_shrunk_to_the_limit(tmp_path) -> None:
    from PIL import Image, ImageDraw

    img = Image.new("RGBA", (3000, 1500), (255, 255, 255, 0))
    ImageDraw.Draw(img).line((0, 0, 3000, 1500), fill=(0, 0, 0, 255), width=9)
    src = tmp_path / "现场照片.png"
    img.save(str(src))
    idx = dx.index_file(src, file_id=13, sha="9d" * 32, name="现场照片.png")
    assert idx.ok and idx.kind == dx.KIND_IMAGE and [p.title for p in idx.pages] == ["现场照片"], idx.said
    outs, said = drawing_pages.render_pages(src, idx, [1], conf=CONF)
    assert sorted(outs) == [1], said
    assert outs[1].px == (1024, 512) and (outs[1].w, outs[1].h) == (1024.0, 512.0)
    with Image.open(str(pages.local_path(outs[1].sha))) as shown:
        assert shown.mode == "RGB" and shown.getpixel((1000, 10)) == (255, 255, 255), "透明的地方垫白纸"

    bad = tmp_path / "坏的.png"
    bad.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\0" * 40)
    idx = dx.index_file(bad, file_id=14, sha="9e" * 32, name="坏的.png")
    assert idx.ok and idx.kind == dx.KIND_IMAGE
    assert drawing_pages.render_pages(bad, idx, [1], conf=CONF) == ({}, drawing_pages.BAD_IMAGE)


# ---------------------------------------------------------------- pdfium 的锁

def test_indexing_and_rendering_hold_the_pdfium_lock(audit, tmp_path) -> None:  # noqa: F811
    """这两份新模块碰 pypdfium2 的每一句都在 `pdfium_guard.held()` 里（开、逐页、渲染、关）。"""
    text = _drawing_pdf(tmp_path / "加工图.pdf")
    scan = S.scan_pdf(tmp_path / "扫描件.pdf", pages=1)
    dxf = _frames_dxf(tmp_path)
    for n, src in enumerate((text, scan, dxf)):
        idx = dx.index_file(src, file_id=n, sha=f"{n}f" * 32, name=src.name)
        assert idx.ok, idx.said
        outs, said = drawing_pages.render_pages(src, idx, [1], conf=CONF)
        assert sorted(outs) == [1], said
    _check(audit)


# ---------------------------------------------------------------- 三步连起来

def test_index_match_and_render_together(tmp_path) -> None:
    """读图 → 对图 → 只出用到的页。任务单三行：图号对上唯一图框（自动给）、图号对上两张（等人点）、
    楼层编号经图上的玻璃编号落到它所在的小图（等人点）；第 4 行的楼层编号在框外那个编号块上，顺着它的加工图号找到图框。"""
    src = _frames_dxf(tmp_path)
    idx = dx.index_file(src, file_id=3, sha=SHA, name="加工图.dxf")
    task = model.ShopTask(task_no="JX260801004.1", order_no="JX260801004", flow=["切割", "磨边"])
    for i, (glass, req) in enumerate((("A-1", "图号：BLJG-101"), ("A-2", "图号BLJG-102"), ("BL-306", "精磨边"),
                                      ("BL-105", "")), start=1):
        task.rows.append(model.TaskRow(seq=i, glass_no=glass, width_mm=1000, height_mm=2000 + i, qty=1,
                                       process_req=req, drawing_refs=refs.refs_in(req)))
    model.assign_row_keys(task.rows)
    matches = match.match_order([task], [idx], {}, conf=CONF)
    m = matches["JX260801004.1"]
    k = idx.page_key
    assert [m.rows[r.row_key] for r in task.rows] == [[k(1)], [k(2), k(3)], [k(3)], [k(1), k(4)]]
    assert {link.page_key: (link.how, link.pending) for link in m.links} == {
        k(1): (mf.HOW_REF, False), k(2): (mf.HOW_REF_MANY, True), k(3): (mf.HOW_REF_MANY, True),
        k(4): (mf.HOW_GLASS, True)}
    assert match.unused_pages([idx], matches) == []

    outs, said = drawing_pages.render_pages(src, idx, sorted(link.page_no for link in m.links), conf=CONF)
    assert sorted(outs) == [1, 2, 3, 4], said
    assert len({out.sha for out in outs.values()}) == 4
