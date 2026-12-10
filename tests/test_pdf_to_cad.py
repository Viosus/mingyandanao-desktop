"""矢量 PDF 图纸 → CAD（`bll/dwg/pdf_classify` + `pdf_vector` + `pdf_scale`，2026-09-14）。

锁的是**会害人的那几格**，不是数字好看：

- 扫描件、以及「扫描图上描了几条线」的，**一律不许转**——转出来只有那几条描线、
  图纸主体在位图里静默丢光，用户却拿到一个看着成功的 DXF（假成功比转不了糟）；
- **没定比例时 `$INSUNITS` 必须是 0**（未指定），不能是 ezdxf `setup=True` 的缺省 6（米）；
- 顶点超上限**拒绝而不是截断**——截断后的图纸与完整的图纸从外观上分不出来；
- **页面旋转要转正**，四个方向都对得上 pdfplumber（它是吃 `/Rotate` 的那一侧）；
- 比例只认图上的注记，**多个不一样的注记就一个都不给**；
- 转不了时**理由一定非空**（界面要拿它置灰并显示 tooltip）。

用例自己用 reportlab 造 PDF，不依赖 `samples/`（真实单据不进 git）。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

pytest.importorskip("pypdfium2")
pytest.importorskip("ezdxf")
reportlab = pytest.importorskip("reportlab")

from bll.dwg import pdf_classify, pdf_scale, pdf_vector  # noqa: E402
from tests.probes_pages import wait_workers  # noqa: E402


# ---------------------------------------------------------------- 造样本

def _canvas(path: Path, size=(600, 400)):
    from reportlab.pdfgen import canvas

    return canvas.Canvas(str(path), pagesize=size)


def _drawing_pdf(path: Path, *, n_rect: int = 120, note: str | None = "1:5",
                 rotate: int = 0) -> Path:
    """造一份「像 CAD 导出的」矢量图纸：够多的分段 + 一行比例注记。"""
    c = _canvas(path, (841.89, 595.28))
    if rotate:
        c.setPageRotation(rotate)
    for i in range(n_rect):
        x = 20 + (i % 12) * 65
        y = 40 + (i // 12) * 45
        c.rect(x, y, 55, 35)                       # 每个矩形 5 段
    c.setFont("Helvetica", 8)
    if note:
        c.drawString(700, 560, f"比例 {note}")
    c.drawString(60, 570, "BL-101")
    c.showPage()
    c.save()
    return path


def _scan_pdf(path: Path, *, lines: int = 0, text: bool = False) -> Path:
    """整页一张图片（扫描件）；`lines` > 0 就在上面再描几条线。"""
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas

    try:
        from PIL import Image
    except ImportError:                             # pragma: no cover - 没装 pillow 就跳过
        pytest.skip("这台机器没有 pillow，造不了扫描件样本")
    img = Image.new("RGB", (400, 300), (250, 250, 250))
    png = path.with_suffix(".png")
    img.save(png)
    c = canvas.Canvas(str(path), pagesize=(600, 400))
    c.drawImage(ImageReader(str(png)), 0, 0, width=600, height=400)
    for i in range(lines):
        c.line(10 + i, 10, 10 + i, 300)
    if text:
        c.setFont("Helvetica", 6)
        c.drawString(20, 20, "OCR 文字层")
    c.showPage()
    c.save()
    return path


# ---------------------------------------------------------------- 判档

def test_scan_and_marked_scan_are_refused_with_a_reason(tmp_path):
    """扫描件与「扫描图上描过线」一律拒绝，且理由非空——界面靠它置灰。"""
    plain = _scan_pdf(tmp_path / "scan.pdf")
    marked = _scan_pdf(tmp_path / "marked.pdf", lines=200)

    k1 = pdf_classify.classify_pdf(plain)
    assert k1.kind == "pdf_scan"
    ok, why = pdf_classify.can_convert(plain)
    assert ok is False and "扫描件" in why

    k2 = pdf_classify.classify_pdf(marked)
    assert k2.kind == "pdf_scan_marked", k2.counts
    ok, why = pdf_classify.can_convert(marked)
    assert ok is False
    # 这一句是这条用例的全部意义：必须说清「转出来只有描线、图纸本身拿不到」
    assert "描" in why and ("拿不到" in why or "丢" in why)


def test_scan_with_an_ocr_text_layer_is_still_a_scan(tmp_path):
    """扫描件 + 不可见 OCR 文字层：按「有没有文字」判会判成文字版，那是错的。"""
    f = _scan_pdf(tmp_path / "ocr.pdf", text=True)
    assert pdf_classify.classify_pdf(f).kind == "pdf_scan"
    assert pdf_classify.can_convert(f)[0] is False


def test_a_real_looking_drawing_is_convertible(tmp_path):
    f = _drawing_pdf(tmp_path / "dwg.pdf")
    kind = pdf_classify.classify_pdf(f)
    assert kind.kind == "pdf_vector", kind.counts
    assert kind.segments >= 500
    assert pdf_classify.can_convert(f)[0] is True


def test_a_contract_sized_pdf_is_not_called_a_drawing(tmp_path):
    """分段少的（合同 / 报表那一类）不叫图纸，但也别一口回绝——说清它是什么。"""
    f = _drawing_pdf(tmp_path / "few.pdf", n_rect=12, note=None)
    kind = pdf_classify.classify_pdf(f)
    assert kind.kind == "pdf_text"
    ok, why = pdf_classify.can_convert(f)
    assert ok is True and "不像图纸" in why


def test_broken_pdf_says_so_and_does_not_pretend_to_be_a_drawing(tmp_path):
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"%PDF-1.4\nnot really a pdf")
    kind = pdf_classify.classify_pdf(bad)
    assert kind.error and kind.kind == "pdf_text"
    ok, why = pdf_classify.can_convert(bad)
    assert ok is False and why


# ---------------------------------------------------------------- 抽几何

def test_page_rotation_is_straightened_the_same_way_pdfplumber_does(tmp_path):
    """pdfium 不吃 /Rotate、pdfplumber 吃。四个方向都要和 pdfplumber 对上，否则整张图躺着。"""
    plumber = pytest.importorskip("pdfplumber")
    from reportlab.pdfgen import canvas

    for rot in (0, 90, 180, 270):
        f = tmp_path / f"r{rot}.pdf"
        c = canvas.Canvas(str(f), pagesize=(600, 400))
        c.setPageRotation(rot)
        c.line(10, 20, 110, 20)
        c.showPage()
        c.save()

        page = pdf_vector.read_page(f)
        mine = [[(round(x, 2), round(y, 2)) for x, y in line] for line in page.polylines]
        with plumber.open(str(f)) as pdf:
            pg = pdf.pages[0]
            height = pg.height
            ref = [[(round(x, 2), round(height - yt, 2)) for x, yt in ln["pts"]]
                   for ln in pg.lines]
        assert mine == ref, f"/Rotate {rot}：我们抽出来 {mine}，pdfplumber 给 {ref}"


def test_geometry_matches_what_was_drawn(tmp_path):
    from reportlab.pdfgen import canvas

    f = tmp_path / "one.pdf"
    c = canvas.Canvas(str(f), pagesize=(600, 400))
    c.rect(100, 50, 200, 120)
    c.showPage()
    c.save()
    page = pdf_vector.read_page(f)
    assert page.rotation == 0 and page.page_pt == (600.0, 400.0)
    xs = [round(p[0], 2) for line in page.polylines for p in line]
    ys = [round(p[1], 2) for line in page.polylines for p in line]
    assert (min(xs), max(xs)) == (100.0, 300.0)
    assert (min(ys), max(ys)) == (50.0, 170.0)      # y 不翻：PDF 与 DXF 同向


# ---------------------------------------------------------------- 写 DXF

def _units(path):
    import ezdxf

    return ezdxf.readfile(str(path)).header.get("$INSUNITS")


def test_no_scale_means_units_are_declared_unknown_not_metres(tmp_path):
    """没定比例时 $INSUNITS 必须是 0（未指定）。

    ezdxf 的 `new(setup=True)` 缺省是 6（米）——不显式写 0，就等于对着一张
    1 单位 = 1 点的图声明「单位是米」，正是铁律 3 要挡的编数。
    """
    src = _drawing_pdf(tmp_path / "d.pdf")
    out, said, stats = pdf_vector.pdf_to_dxf(src, tmp_path / "d.dxf")
    assert out and stats["mm_per_pt"] is None
    assert _units(out) == 0
    assert "没有定比例" in said or "没定比例" in said


def test_scaled_output_is_millimetres_and_scaled_by_exactly_that_factor(tmp_path):
    """按 1:5 出图，几何要正好放大 1.763889 倍（= 5 × 25.4/72），单位声明成毫米。

    比的是**同一份 PDF 的两次产物**，不比页面尺寸——页面多大取决于图上画了什么，
    而这条用例要锁的是「比例有没有原样乘进去」。
    """
    import ezdxf
    from ezdxf.bbox import extents

    src = _drawing_pdf(tmp_path / "d.pdf")
    mm = pdf_scale.mm_per_pt_of(1, 5)
    plain, _s1, _t1 = pdf_vector.pdf_to_dxf(src, tmp_path / "plain.dxf")
    scaled, _s2, stats = pdf_vector.pdf_to_dxf(src, tmp_path / "s.dxf", mm_per_pt=mm)
    assert plain and scaled and _units(scaled) == 4 and stats["mm_per_pt"] == mm

    a = extents(ezdxf.readfile(plain).modelspace(), fast=True)
    b = extents(ezdxf.readfile(scaled).modelspace(), fast=True)
    assert abs(b.size.x / a.size.x - mm) < 1e-9
    assert abs(b.size.y / a.size.y - mm) < 1e-9
    # A4 横 841.89pt 宽，按 1:5 整幅就是 1485mm——换算本身也钉一下
    assert abs(841.89 * mm - 1485.0) < 0.01


def test_too_many_points_is_refused_not_silently_truncated(tmp_path):
    """超上限**拒绝**：截断后的图纸和完整的图纸从外观上分不出来，比不转危险。"""
    src = _drawing_pdf(tmp_path / "d.pdf")
    out, said, stats = pdf_vector.pdf_to_dxf(src, tmp_path / "d.dxf",
                                             params={"max_points": 10})
    assert out == ""
    assert not (tmp_path / "d.dxf").exists()
    assert "顶点" in said and "max_points" in said
    assert stats["cap"] == 10 and stats["points"] > 10


def test_layers_and_chinese_text_style(tmp_path):
    import ezdxf

    src = _drawing_pdf(tmp_path / "d.pdf")
    out, _said, _stats = pdf_vector.pdf_to_dxf(src, tmp_path / "d.dxf")
    doc = ezdxf.readfile(str(out))
    names = {layer.dxf.name for layer in doc.layers}
    assert pdf_vector.LAYER_LINE in names and pdf_vector.LAYER_TEXT in names
    assert pdf_vector.TEXT_STYLE in doc.styles       # 不用 txt.shx，否则中文是问号方框
    texts = [e.dxf.text for e in doc.modelspace() if e.dxftype() == "TEXT"]
    assert "BL-101" in texts


def test_scan_is_refused_by_the_converter_too(tmp_path):
    """闸门不能只装在界面上：直接调 pdf_to_dxf 也要拒。"""
    src = _scan_pdf(tmp_path / "scan.pdf", lines=200)
    out, said, _stats = pdf_vector.pdf_to_dxf(src, tmp_path / "x.dxf")
    assert out == "" and not (tmp_path / "x.dxf").exists()
    assert "描" in said


# ---------------------------------------------------------------- 比例

def test_scale_comes_from_the_note_and_asks_for_confirmation(tmp_path):
    src = _drawing_pdf(tmp_path / "d.pdf", note="1:5")
    found = pdf_scale.recover_scale(src)
    assert found.source == "note" and found.note_text == "1:5"
    assert abs(found.mm_per_pt - 25.4 / 72 * 5) < 1e-12
    # 只有一个来源、没人印证过 → 必须回显给人点头，绝不静默采用（铁律 2）
    assert found.needs_confirm is True


def test_two_different_notes_give_nothing(tmp_path):
    found = pdf_scale.scale_from_texts(["比例 1:5", "比例 1:10"])
    assert found.source == "conflict" and found.mm_per_pt is None
    assert "1:5" in found.say and "1:10" in found.say


def test_no_note_means_no_scale_and_says_what_the_units_are(tmp_path):
    src = _drawing_pdf(tmp_path / "d.pdf", note=None)
    found = pdf_scale.recover_scale(src)
    assert found.source == "none" and found.mm_per_pt is None
    # 2026-09-28 铁律 12：说清没定比例、单位是什么，不接「在 CAD 里按已知尺寸缩放」那句下一步
    assert "没法定比例" in found.say and "1 个 PDF 点" in found.say and "缩放" not in found.say


def test_full_width_colon_and_slash_are_both_read():
    assert pdf_scale.scale_from_texts(["比例 1：50"]).mm_per_pt == pdf_scale.mm_per_pt_of(1, 50)
    assert pdf_scale.scale_from_texts(["1/100"]).mm_per_pt == pdf_scale.mm_per_pt_of(1, 100)


def test_dates_and_numbers_are_not_mistaken_for_a_scale():
    assert pdf_scale.scale_from_texts(["2026-09-14", "1736×4653.8", "BL-101"]).source == "none"


# ---------------------------------------------------------------- 出口

def test_exporter_returns_path_and_chinese_and_registers(tmp_path, monkeypatch):
    from bll import exports
    from bll.formats import exporters

    monkeypatch.setattr(exports, "export_root", lambda: tmp_path / "exports")
    src = _drawing_pdf(tmp_path / "d.pdf")
    path, said = exporters.export_pdf_dxf(src)
    assert path and Path(path).is_file() and Path(path).suffix == ".dxf"
    assert "已转成 DXF" in said
    # 没传比例：说明里要把图上读到的比例作为**建议**附上，但产物不按它缩
    assert "1:5" in said
    import ezdxf

    assert ezdxf.readfile(path).header.get("$INSUNITS") == 0


def test_exporter_refuses_a_scan_with_a_reason(tmp_path, monkeypatch):
    from bll import exports
    from bll.formats import exporters

    monkeypatch.setattr(exports, "export_root", lambda: tmp_path / "exports")
    src = _scan_pdf(tmp_path / "scan.pdf")
    path, said = exporters.export_pdf_dxf(src)
    assert path == "" and said and "扫描件" in said
    ok, why = exporters.can_convert_pdf(src)
    assert ok is False and why == said or why      # 理由一定非空


# ---------------------------------------------------------------- 格式页那棵树

def test_the_convert_tree_offers_pdf_to_dxf_and_greys_it_out_with_a_reason(tmp_path):
    """两条新条目要在树里；转不了时**双击必须把中文原因写到提示条上**（点了没反应最糟）。"""
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication

    from activity.format_activity import _DXF_HANDLERS, _TARGETS, FormatActivity

    # 2026-09-16 下拉简化成五条（用户「直接简化成这几个选项」）：两条 PDF 转 DXF 不再是
    # 树上的两项，而是「转 DXF」下面那个框里的两种做法——能选哪几种由文件本身决定。
    assert "dxf" in {k for k, _label in _TARGETS}
    assert {"pdf_raw", "pdf_scaled"} <= set(_DXF_HANDLERS)

    QApplication.instance() or QApplication([])
    page = FormatActivity()
    page._exec_dialogs = False                                     # noqa: SLF001

    # 没选文件：说清要选什么，而不是静默
    why = page._convert_blocked("dxf")                             # noqa: SLF001
    assert why and "还没有文件" in why

    # 选了一份扫描件：转 DXF 这条仍然可用（扫描件能铺描图底），但**不提供**矢量那两种做法
    scan = _scan_pdf(tmp_path / "scan.pdf")
    page.open_path(str(scan))                                      # noqa: SLF001
    wait_workers(page)          # 扫描件会起一条识别线程（mock 模式，很快）
    ways = {k for k, _t, _ok in page._options_for("dxf")}    # noqa: SLF001
    assert "underlay" in ways and "pdf_raw" not in ways, ways

    # 选了一份真图纸：矢量那两种做法出现，闸门放行
    # 2026-09-18 框放开成多份之后要先清空：不清的话框里是「扫描件 + 图纸」两份，
    # 挡住转 DXF 的理由会变成「一次只对一份」，盖住这条用例真正想验的那一条
    page._src_box.clear_files()                                    # noqa: SLF001
    drawing = _drawing_pdf(tmp_path / "d.pdf")
    page.open_path(str(drawing))                                   # noqa: SLF001
    wait_workers(page)
    ways = {k for k, _t, _ok in page._options_for("dxf")}    # noqa: SLF001
    assert {"pdf_raw", "pdf_scaled"} <= ways, ways
    assert page._convert_blocked("dxf") == ""                      # noqa: SLF001

    # 不是 PDF 的图片：转 DXF 这条仍然可用（能铺描图底 / 自动描线），
    # 但矢量那两种做法**不出现**——它们只对 CAD 导出的矢量 PDF 成立
    from PIL import Image

    png = tmp_path / "x.png"
    Image.new("RGB", (8, 8), "white").save(png, format="PNG")
    page.open_path(str(png))                                       # noqa: SLF001
    wait_workers(page)
    ways = {k for k, _t, _ok in page._options_for("dxf")}    # noqa: SLF001
    assert "underlay" in ways and "pdf_raw" not in ways, ways


def test_scaled_entry_refuses_without_a_note_and_never_scales_silently(tmp_path, monkeypatch):
    """图上没写比例就不给数；写了也要经确认——比例错了玻璃就切错（铁律 2/3）。"""
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication

    from bll import exports
    from activity.format_activity import FormatActivity

    monkeypatch.setattr(exports, "export_root", lambda: tmp_path / "exports")
    QApplication.instance() or QApplication([])
    page = FormatActivity()
    page._exec_dialogs = False                                     # noqa: SLF001

    no_note = _drawing_pdf(tmp_path / "nonote.pdf", note=None)
    page._source_path = str(no_note)                               # noqa: SLF001
    page._export_pdf_dxf_scaled()                                  # noqa: SLF001
    assert "没找到比例注记" in page._hint.text()                    # noqa: SLF001
    assert not (tmp_path / "exports").is_dir() or not list((tmp_path / "exports").glob("*.dxf"))

    # 有注记：**第一次只回显，不出图**；再点一次才转（两步式代替模态确认框）。
    # 2026-09-28 铁律 12：回显不再是一句「没问题就再点一次「确认转换」」，而是**按钮上的字**
    # 换成「按 1:5 转换」、提示条写「比例 1:5」——下一次点会做的事就写在按钮上
    with_note = _drawing_pdf(tmp_path / "note.pdf", note="1:5")
    page._source_path = str(with_note)                             # noqa: SLF001
    page._export_pdf_dxf_scaled()                                  # noqa: SLF001
    assert page._hint.text() == "比例 1:5"                          # noqa: SLF001
    assert page._confirm_btn.text() == "按 1:5 转换"                # noqa: SLF001
    assert "双击" not in page._hint.text() and "再点" not in page._hint.text()  # noqa: SLF001
    assert not (tmp_path / "exports").is_dir() or not list((tmp_path / "exports").glob("*.dxf"))

    page._export_pdf_dxf_scaled()                                  # noqa: SLF001
    made = list((tmp_path / "exports").glob("*.dxf"))
    assert len(made) == 1, page._hint.text()                       # noqa: SLF001
    assert page._confirm_btn.text() == "确认转换", "转完按钮上的字要回来"   # noqa: SLF001
    import ezdxf

    assert ezdxf.readfile(str(made[0])).header.get("$INSUNITS") == 4

    # 换一份图（比例不一样）要重新回显，不能顺着上一次的确认直接转
    other = _drawing_pdf(tmp_path / "other.pdf", note="1:10")
    page._source_path = str(other)                                 # noqa: SLF001
    page._export_pdf_dxf_scaled()                                  # noqa: SLF001
    assert "1:10" in page._hint.text()                             # noqa: SLF001
    assert page._confirm_btn.text() == "按 1:10 转换"               # noqa: SLF001
    assert len(list((tmp_path / "exports").glob("*.dxf"))) == 1


def _scaled_page(tmp_path, monkeypatch):
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication

    from bll import exports
    from activity.format_activity import FormatActivity

    monkeypatch.setattr(exports, "export_root", lambda: tmp_path / "exports")
    QApplication.instance() or QApplication([])
    page = FormatActivity()
    page._exec_dialogs = False                                     # noqa: SLF001
    return page


def _dxf_made(tmp_path) -> list:
    out = tmp_path / "exports"
    return list(out.glob("*.dxf")) if out.is_dir() else []


def test_scaled_entry_is_confirmed_by_pressing_the_confirm_button_again(tmp_path, monkeypatch):
    """P9（2026-09-25）：照着回显做，真的能出图。

    这条的入口早就不是「中间那棵树上的一项、双击它」了（2026-09-16 下拉简化成五条）：
    现在是「转成什么格式」选「转 DXF」、「转 DXF 的做法」选「按图上的比例」、点「确认转换」。
    2026-09-28 铁律 12：第一次点之后**按钮上的字**变成「按 1:5 转换」（回显就在按钮上），
    提示条写「比例 1:5」；再点那颗键才出图。这里**只按真按钮**，不直接调出口方法。
    """
    page = _scaled_page(tmp_path, monkeypatch)
    drawing = _drawing_pdf(tmp_path / "note.pdf", note="1:5")
    page.open_path(str(drawing))
    wait_workers(page)
    page._fmt_combo.setCurrentIndex(page._fmt_combo.findData("dxf"))     # noqa: SLF001
    i = page._layout_combo.findData("pdf_scaled")                        # noqa: SLF001
    assert i >= 0, "矢量图纸转 DXF 要摆出「按图上的比例」这一条"
    page._layout_combo.setCurrentIndex(i)                                # noqa: SLF001
    assert page._confirm_btn.isEnabled(), page._hint.text()              # noqa: SLF001
    assert page._confirm_btn.text() == "确认转换"                         # noqa: SLF001

    page._confirm_btn.click()                                            # noqa: SLF001
    said = page._hint.text()                                             # noqa: SLF001
    assert said == "比例 1:5", said
    assert page._confirm_btn.text() == "按 1:5 转换"                      # noqa: SLF001
    assert _dxf_made(tmp_path) == [], "第一次只回显，不许出图"

    page._confirm_btn.click()                                            # noqa: SLF001
    assert len(_dxf_made(tmp_path)) == 1, page._hint.text()              # noqa: SLF001
    assert page._confirm_btn.text() == "确认转换"                         # noqa: SLF001


def test_leaving_the_scaled_entry_drops_the_echo_and_the_button_label(tmp_path, monkeypatch):
    """回显过的比例只对「这一份图 + 按图上的比例这一条」算数：换了格式，按钮上的字
    回到「确认转换」，**再换回来要重新回显**——不然按钮写着「确认转换」、点下去却按上一次
    看过的比例出了图，人没在按钮上看见过那个比例（铁律 2）。"""
    page = _scaled_page(tmp_path, monkeypatch)
    drawing = _drawing_pdf(tmp_path / "note.pdf", note="1:5")
    page.open_path(str(drawing))
    wait_workers(page)
    page._fmt_combo.setCurrentIndex(page._fmt_combo.findData("dxf"))     # noqa: SLF001
    page._layout_combo.setCurrentIndex(page._layout_combo.findData("pdf_scaled"))   # noqa: SLF001
    page._confirm_btn.click()                                            # noqa: SLF001
    assert page._confirm_btn.text() == "按 1:5 转换"                      # noqa: SLF001

    page._fmt_combo.setCurrentIndex(page._fmt_combo.findData("xlsx"))    # noqa: SLF001
    assert page._confirm_btn.text() == "确认转换"                         # noqa: SLF001
    assert page._pending_scale is None                                   # noqa: SLF001
    page._fmt_combo.setCurrentIndex(page._fmt_combo.findData("dxf"))     # noqa: SLF001
    page._layout_combo.setCurrentIndex(page._layout_combo.findData("pdf_scaled"))   # noqa: SLF001
    assert page._confirm_btn.text() == "确认转换"                         # noqa: SLF001
    page._confirm_btn.click()                                            # noqa: SLF001
    assert _dxf_made(tmp_path) == [], "换回来要重新回显，不许顺着上一次的确认直接出图"
    assert page._confirm_btn.text() == "按 1:5 转换"                      # noqa: SLF001


def test_scaled_echo_belongs_to_one_file_not_to_a_number(tmp_path, monkeypatch):
    """回显确认的是**这一份图**上写的比例（铁律 2：参数原值回显给用户，点确认才执行）。

    原先只记了一个数：甲图回显过 1:5，换成同样写着 1:5 的乙图，点一次就直接出图了
    ——乙图上那个比例人一眼都没看过。换了文件就得重新回显。
    """
    page = _scaled_page(tmp_path, monkeypatch)
    first = _drawing_pdf(tmp_path / "甲.pdf", note="1:5")
    second = _drawing_pdf(tmp_path / "乙.pdf", note="1:5")
    page._source_path = str(first)                                       # noqa: SLF001
    page._export_pdf_dxf_scaled()                                        # noqa: SLF001
    assert page._confirm_btn.text() == "按 1:5 转换"                      # noqa: SLF001

    page._source_path = str(second)                                      # noqa: SLF001
    page._export_pdf_dxf_scaled()                                        # noqa: SLF001
    assert _dxf_made(tmp_path) == [], "乙图的比例还没回显过，不许直接出图"
    assert page._hint.text() == "比例 1:5"                                # noqa: SLF001
    assert page._pending_scale[0] == str(second)                         # noqa: SLF001

    page._export_pdf_dxf_scaled()                                        # noqa: SLF001
    assert len(_dxf_made(tmp_path)) == 1, page._hint.text()              # noqa: SLF001


# ---------------------------------------------------------------- 图号/日期/时间不是比例（2026-09-15 审出）

def test_a_drawing_number_suffix_is_not_a_scale() -> None:
    """`T6-01/5` 这类图号后缀**不许**被当成比例——这是这条链上最危险的一处。

    `_RATIO_RE` 连 `/` 一起认（图上确有写 `1/100` 的，见下面那条测试），
    于是 `图号 T6-01/5` 会被抓成「01/5」，算出来的 `mm_per_pt` 与真实 1:5
    **一模一样**（1.763889）。界面上那句「图上写着比例 01/5」只有盯着看的人
    才分得出它不是 `1:5`——要是那张图真实比例是 1:10，玻璃就按一半尺寸切出去。
    本仓留档里的 `T6-01 玻璃提料单-分单-0804.xls` 就是这种图号形态，不是极端例子。
    """
    from bll.dwg import pdf_scale

    found = pdf_scale.scale_from_texts(["图号 T6-01/5", "材质 6mm"])
    assert not found.found and found.mm_per_pt is None
    assert found.source == "none"


def test_a_clock_time_is_not_a_scale() -> None:
    """`10:30` 是打印时间不是比例（两侧都不是 1 的一律不认）。"""
    from bll.dwg import pdf_scale

    assert pdf_scale.scale_from_texts(["打印时间 10:30", "A3"]).mm_per_pt is None


def test_a_slash_date_is_not_a_scale() -> None:
    """`2026/09/14` 会被抓成「2026/09」。短横那种（`2026-09-14`）原先就挡住了，
    斜杠这种没有——图签上两种写法都常见。"""
    from bll.dwg import pdf_scale

    assert pdf_scale.scale_from_texts(["制图 2026/09/14", "审核 张三"]).mm_per_pt is None


def test_a_date_in_the_title_block_no_longer_blocks_a_real_scale() -> None:
    """图签里有日期时，真比例仍要认得出来。

    改之前这两条会一起进候选表 → 判成「冲突」→ 拒绝出数；也就是说**带日期的图签
    基本都用不上自动比例**。安全但没用，属于这次一并修掉的副作用。
    """
    from bll.dwg import pdf_scale

    found = pdf_scale.scale_from_texts(["比例 1:5", "2026/09/14"])
    assert found.found and found.note_text == "1:5"
    assert found.mm_per_pt == pdf_scale.mm_per_pt_of(1, 5)


def test_real_scale_notations_still_work() -> None:
    """四种真实写法一个都不许误伤（`1/100` 那条原本就有测试锁着）。"""
    from bll.dwg import pdf_scale

    for text, (num, den) in (("比例 1:5", (1, 5)), ("1/100", (1, 100)),
                             ("比例 1：50", (1, 50)), ("比例 2:1", (2, 1))):
        found = pdf_scale.scale_from_texts([text])
        assert found.mm_per_pt == pdf_scale.mm_per_pt_of(num, den), text
