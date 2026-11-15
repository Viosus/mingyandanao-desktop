"""转换前确认 PDF 方向（2026-09-18 用户拍板）。

用户先报「pdf 有些时候如果没有旋转过就读不出来了」，随后定做法：
**「很简单，pdf 在转换前给用户一个自动预览弹窗，让用户确定旋转就行。」**

**这一下确认的不是好不好看，是数对不对**（同日 21 个 agent 逐层实测出来的）：
一页横躺着的 PDF，pdfplumber 划出来的表会**整张转置**，其中一个躺向上每一格的字符串
还是**倒着的**——`93395.15` 会变成 `51.59339`，而 `check_numbers` 那道防幻觉闸门
**拦不住**（倒过来的数本来就在原文里，回查必然查得到）。所以这份用例的重头戏是
最后那条 `test_turning_a_sideways_page_upright_fixes_the_table`：**证明这个功能
真能治那个病**，不是只证明弹窗弹得出来。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tests.probes_pages import wait_workers  # noqa: E402

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

pytest.importorskip("pypdfium2")
pytest.importorskip("reportlab")


def _rotation(path) -> int:
    """第 1 页在文件里写着的 `/Rotate`（度）——直接问 pdfium，不经过被测模块（原先借的是
    `pdf_rotate.current_rotation`，它只剩用例在调，2026-10-04 删了）。开、读、关都在锁里。"""
    import pypdfium2 as pdfium

    from bll import pdfium_guard

    with pdfium_guard.held():
        doc = pdfium.PdfDocument(str(path))
        page = doc[0]
        try:
            return int(page.get_rotation()) % 360
        finally:
            pdfium_guard.close_quietly(page, doc)


def _upright_pdf(path: Path) -> Path:
    """一页正立的 PDF，上面有一张有框线的表。"""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    c = canvas.Canvas(str(path), pagesize=A4)
    w, h = A4
    rows = [["编号", "高度", "宽度", "金额"],
            ["BL-01", "4653", "1736", "93395.15"],
            ["BL-02", "3554", "1614", "11667.35"]]
    x0, y0, cw, ch = 60, h - 120, 110, 26
    for r, row in enumerate(rows):
        for col, text in enumerate(row):
            c.rect(x0 + col * cw, y0 - r * ch, cw, ch, stroke=1, fill=0)
            c.drawString(x0 + col * cw + 4, y0 - r * ch + 8, text)
    c.showPage()
    c.save()
    return path


def _sideways_pdf(path: Path) -> Path:
    """**内容横躺着画进竖版纸**、页面本身没有 /Rotate 标记的那一种。

    这正是用户那句「没有旋转过」的形态：文件从没被转过，而纸上的字是躺的。
    """
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    c = canvas.Canvas(str(path), pagesize=A4)
    w, h = A4
    c.saveState()
    c.translate(w, 0)
    c.rotate(90)                    # 之后画的东西整体躺 90 度
    rows = [["编号", "高度", "宽度", "金额"],
            ["BL-01", "4653", "1736", "93395.15"],
            ["BL-02", "3554", "1614", "11667.35"]]
    x0, y0, cw, ch = 60, w - 120, 110, 26
    for r, row in enumerate(rows):
        for col, text in enumerate(row):
            c.rect(x0 + col * cw, y0 - r * ch, cw, ch, stroke=1, fill=0)
            c.drawString(x0 + col * cw + 4, y0 - r * ch + 8, text)
    c.restoreState()
    c.showPage()
    c.save()
    return path


# ---------------------------------------------------------------- bll：转正那一层

def test_turn_zero_does_not_copy_the_file(tmp_path) -> None:
    """绝大多数单据本来就是正的，**不该为它们平白生一份副本**。"""
    from bll.formats import pdf_rotate

    src = _upright_pdf(tmp_path / "正的.pdf")
    out, why = pdf_rotate.apply_turns(src, {0: 0})
    assert out == src and why == ""


def test_the_chosen_turn_is_really_written_into_the_copy(tmp_path) -> None:
    """人选的角度要**真的写进 /Rotate**——这正是他现在到看图软件里手动做的那一下，
    下游四条路（抽文字 / 划表 / 渲染 / 整份直发给模型）看到的才是同一份摆正了的文件。"""
    from bll.formats import pdf_rotate

    src = _upright_pdf(tmp_path / "要转的.pdf")
    out, why = pdf_rotate.apply_turns(src, {0: 90}, out_dir=tmp_path / "cache")
    assert out != src and out.is_file()
    assert _rotation(out) == 90
    assert "90" in why
    assert _rotation(src) == 0, "原件一个字节都不许动"


def test_the_same_file_and_turn_hits_the_cache(tmp_path) -> None:
    from bll.formats import pdf_rotate

    src = _upright_pdf(tmp_path / "a.pdf")
    first, _ = pdf_rotate.apply_turns(src, {0: 90}, out_dir=tmp_path / "cache")
    again, _ = pdf_rotate.apply_turns(src, {0: 90}, out_dir=tmp_path / "cache")
    assert first == again
    assert len(list((tmp_path / "cache").rglob("*.pdf"))) == 1


def test_a_changed_file_does_not_hit_the_old_copy(tmp_path) -> None:
    """同名文件被换过内容时不能命中旧副本——那会拿着上一份文件的内容去转，
    而且一个字都不会说。"""
    import os
    import time

    from bll.formats import pdf_rotate

    src = tmp_path / "会变的.pdf"
    _upright_pdf(src)
    first, _ = pdf_rotate.apply_turns(src, {0: 90}, out_dir=tmp_path / "cache")
    time.sleep(1.1)                         # 名字里算了改动时间（秒），要跨过一秒
    _sideways_pdf(src)
    os.utime(src, None)
    again, _ = pdf_rotate.apply_turns(src, {0: 90}, out_dir=tmp_path / "cache")
    assert again != first


def test_preview_comes_out_for_every_turn(tmp_path) -> None:
    from bll.formats import pdf_rotate

    src = _upright_pdf(tmp_path / "预览.pdf")
    for turn in (0, 90, 180, 270):
        png, said = pdf_rotate.preview_png(src, turn=turn)
        assert png[:4] == b"\x89PNG", turn
        assert "第 1 页 / 共 1 页" in said


def test_preview_shows_a_rotated_page_the_way_viewers_do(tmp_path) -> None:
    """写着 /Rotate 90 的竖版 A4 在看图软件里是横的；预览也要是横的（2026-10-14 查实：原先把 /Rotate 再传一遍、多转一次，
    人照着预览「转正」，写进副本的角度就错了）。"""
    import io

    import pypdfium2 as pdfium
    from PIL import Image

    from bll.formats import pdf_rotate

    src = _upright_pdf(tmp_path / "竖版.pdf")
    doc = pdfium.PdfDocument(str(src))
    doc[0].set_rotation(90)
    turned = tmp_path / "写着转90.pdf"
    doc.save(str(turned))
    doc.close()

    def size(path, turn):
        png, _said = pdf_rotate.preview_png(path, turn=turn, max_px=400)
        return Image.open(io.BytesIO(png)).size

    w0, h0 = size(src, 0)
    assert h0 > w0                                         # 竖版本来就是竖的
    w, h = size(turned, 0)
    assert w > h, "写着 /Rotate 90 的页预览要是横的（同看图软件）"
    w, h = size(turned, 90)
    assert h > w


def test_a_broken_pdf_says_so_in_chinese(tmp_path) -> None:
    """读不出要说人话、不抛——这条线上抛异常的表现正好是「点了没反应」（铁律 6）。"""
    from bll.formats import pdf_rotate

    bad = tmp_path / "坏的.pdf"
    bad.write_bytes(b"%PDF-1.4 this is not a pdf")
    png, said = pdf_rotate.preview_png(bad)
    assert png == b"" and said
    assert "Traceback" not in said and "Error" not in said
    out, why = pdf_rotate.apply_turns(bad, {0: 90}, out_dir=tmp_path / "cache")
    assert out == bad, "转不动就退回原件，别把这一趟整个作废"
    assert "没能" in why


# ---------------------------------------------------------------- 这扇窗

def test_the_dialog_starts_at_no_turn_and_the_buttons_move_it(tmp_path) -> None:
    """缺省不转；「这一页…」那几颗动的是选中的这一页（2026-10-14 起逐页，`turns()` 按页交回）。"""
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    from ui.widgets.pdf_rotate_dialog import PdfRotateDialog

    dlg = PdfRotateDialog(_upright_pdf(tmp_path / "窗.pdf"))
    assert dlg.turns() == {}, "缺省不转——绝大多数单据本来就是正的"
    dlg._right.click()                                       # noqa: SLF001
    assert dlg.turns() == {0: 90}
    dlg._right.click()                                       # noqa: SLF001
    assert dlg.turns() == {0: 180}
    dlg._left.click()                                        # noqa: SLF001
    assert dlg.turns() == {0: 90}
    assert dlg._list.isHidden()                              # noqa: SLF001 - 一页的文件不摆那一列缩略图
    assert dlg._all_row.isHidden()                           # noqa: SLF001 - 也不摆「全部…」那一排
    dlg.close()


def _two_page_pdf(path: Path) -> Path:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    c = canvas.Canvas(str(path), pagesize=A4)
    for i in (1, 2):
        c.drawString(60, 700, f"第 {i} 页")
        c.showPage()
    c.save()
    return path


def test_the_buttons_carry_only_their_names(tmp_path) -> None:
    """键上只有名字（2026-09-28 铁律 12），悬停与读屏名不接「：一句说明」；
    2026-10-14 起是「这一页…」「全部…」两排带字的键，原先那四颗图标键（转两颗、翻页两颗）没了——翻页靠左边那一列。"""
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    from ui.widgets.pdf_rotate_dialog import PdfRotateDialog

    dlg = PdfRotateDialog(_two_page_pdf(tmp_path / "两页.pdf"))
    names = {dlg._left: "这一页逆时针转", dlg._right: "这一页顺时针转",          # noqa: SLF001
             dlg._flip: "这一页转 180 度", dlg._all_left: "全部逆时针转",          # noqa: SLF001
             dlg._all_right: "全部顺时针转", dlg._all_flip: "全部转 180 度",       # noqa: SLF001
             dlg._all_reset: "全部不转"}                                            # noqa: SLF001
    for btn, name in names.items():
        assert btn.text() == name
        assert btn.toolTip() in ("", name), (btn.toolTip(), name)
    assert dlg._list.count() == 2                            # noqa: SLF001
    dlg._list.setCurrentRow(1)                               # noqa: SLF001
    assert dlg._page == 2                                    # noqa: SLF001
    dlg.close()


def test_the_dialog_asks_only_the_question(tmp_path) -> None:
    """窗里只剩问题 + 文件名（2026-09-28 铁律 12）：原先那句「歪着的转正了再转格式——
    方向不对，模型多半认不出上面的字」删了。"""
    from PySide6.QtWidgets import QApplication, QLabel

    QApplication.instance() or QApplication([])
    from ui.widgets.pdf_rotate_dialog import PdfRotateDialog

    dlg = PdfRotateDialog(_upright_pdf(tmp_path / "正的.pdf"), display_name="下单资料.pdf")
    texts = [w.text() for w in dlg.findChildren(QLabel)]
    assert "下单资料.pdf：方向对吗？" in texts, texts
    assert not any("模型多半认不出" in t or "转正了再转" in t for t in texts), texts
    dlg.close()


def test_the_dialog_text_is_plain_chinese(tmp_path) -> None:
    """铁律 5：纯文字，不许 emoji / 象形字符。

    **判据借仓库自己那一份**（`tests/test_plain_text_ui._pictograph_in`），
    不在这儿另写一套——另写一套的下场是两处标准不一致，改了一处另一处还错着。
    """
    from PySide6.QtWidgets import QApplication, QLabel, QPushButton

    from tests.test_plain_text_ui import _pictograph_in      # noqa: PLC2701

    QApplication.instance() or QApplication([])
    from ui.widgets.pdf_rotate_dialog import PdfRotateDialog

    dlg = PdfRotateDialog(_upright_pdf(tmp_path / "文案.pdf"))
    said = " ".join([dlg.windowTitle()]
                    + [w.text() for w in dlg.findChildren(QLabel)]
                    + [b.text() for b in dlg.findChildren(QPushButton)])
    assert said.strip()
    assert _pictograph_in(said) == "", said
    dlg.close()


# ---------------------------------------------------------------- 接到页面上

def _page():
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    from activity.format_activity import FormatActivity

    p = FormatActivity()
    p._exec_dialogs = False        # noqa: SLF001
    p.refresh()
    return p


def test_offscreen_never_pops_the_dialog(tmp_path) -> None:
    """离屏用例里不真弹窗，按「不转」走——老用例的行为逐字不变。"""
    page = _page()
    page.open_path(str(_upright_pdf(tmp_path / "离屏.pdf")))
    wait_workers(page)
    assert page._confirm_pdf_rotation("xlsx") is True         # noqa: SLF001
    assert page._rotated == {}                                # noqa: SLF001


def test_dxf_is_left_alone(tmp_path) -> None:
    """转 DXF 那条自己按 /Rotate 算坐标（`pdf_vector._rotate_page`），
    再给它一份转过的副本等于转两次。"""
    from activity.format_activity import FormatActivity

    assert "dxf" not in FormatActivity._ROTATE_TARGETS       # noqa: SLF001
    assert set(FormatActivity._ROTATE_TARGETS) == {          # noqa: SLF001
        "text", "xlsx", "pdf", "docx", "image"}


def test_the_switch_defaults_to_on_even_without_the_config_key(monkeypatch) -> None:
    """升级上来的机器读不到新增的配置格（`bll/config` 命中第一份就整份返回、
    不与模板合并）——**代码层缺省必须是「弹」**，否则这个功能在那些机器上
    等于不存在，而且一句话都不会说。这个坑本仓踩过三次。"""
    import bll.config as cfg

    page = _page()
    monkeypatch.setattr(cfg, "load_formats_config", lambda: {"pdf": {"min_page_chars": 8}})
    assert page._ask_rotation_on() is True                    # noqa: SLF001
    monkeypatch.setattr(cfg, "load_formats_config",
                        lambda: {"pdf": {"confirm_rotation": False}})
    assert page._ask_rotation_on() is False                   # noqa: SLF001


def test_the_rotated_copy_replaces_the_original_only_when_converting(tmp_path) -> None:
    """副本只在 `_run_export` 那一处顶掉原件；判档、计数、界面上的名字仍看原件。"""
    page = _page()
    src = _upright_pdf(tmp_path / "原件.pdf")
    page.open_path(str(src))
    wait_workers(page)
    fake = tmp_path / "转正的.pdf"
    fake.write_bytes(src.read_bytes())
    page._rotated = {str(src): str(fake)}                     # noqa: SLF001

    sent = {}
    page._run_export = lambda fn, label, *, multi=False, **kw: sent.update(  # noqa: SLF001
        src=([page._rotated.get(p, p) for p in page._all_sources()] if multi  # noqa: SLF001
             else page._rotated.get(page._source_path, page._source_path)))   # noqa: SLF001
    page._export_text()                                       # noqa: SLF001
    assert sent["src"] == [str(fake)]
    assert page._source_path == str(src), "原件路径不许被顶掉"     # noqa: SLF001


# ---------------------------------------------------------------- 这才是重头戏

def test_turning_a_sideways_page_upright_fixes_the_table(tmp_path) -> None:
    """**证明这个功能真能治那个病**，不是只证明窗弹得出来。

    一页横躺着的 PDF（内容躺着画进竖版纸、页面没有 /Rotate 标记）：
    pdfplumber 划出来的表是**转置**的——行列反了。人在预览窗里转正之后，
    同一份文件划出来就是正的。这一条锁住「转正确实改变了读出来的结果」。
    """
    pdfplumber = pytest.importorskip("pdfplumber")
    from bll.formats import pdf_rotate

    src = _sideways_pdf(tmp_path / "躺着的.pdf")
    assert _rotation(src) == 0, "这就是用户说的「没有旋转过」"

    def shape(path):
        with pdfplumber.open(str(path)) as pdf:
            page = pdf.pages[0]
            upright = sum(1 for c in page.chars if c.get("upright"))
            tables = page.extract_tables() or []
            first = tables[0] if tables else []
            return upright, len(page.chars), (len(first), len(first[0]) if first else 0)

    up_before, total, shape_before = shape(src)
    assert up_before == 0 and total > 0, "躺着的页上一个正立的字都没有"

    fixed, _why = pdf_rotate.apply_turns(src, {0: 270}, out_dir=tmp_path / "cache")
    up_after, _n, shape_after = shape(fixed)
    assert up_after == total, "转正之后每个字都是正立的"
    assert shape_after != shape_before, (
        f"转正前后划出来的表应当不一样（转置）：{shape_before} -> {shape_after}")
    assert shape_after[0] == 3 and shape_after[1] == 4, (
        f"正立时应当是 3 行 4 列，实际 {shape_after}")
