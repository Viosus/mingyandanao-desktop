"""几份文件转成一份（2026-09-18 用户「那就改成接受多份转」）。

起因是他先问「现在是否不支持多个文件转成一个文件」——查实**整条链都只认一份**
（框 `single=True`、`read_content(src)`、`fill_doc_form`、渲染器全是单数），
而且拖到页面空白处会**一声不吭丢掉除第一份以外的全部**。

这份用例盯的是几份并起来最容易悄悄出错的那几件：
- 并进去的每一份都要标明出处（产物上分得清哪段来自哪份单据）；
- **读不出来的那几份要点名**——「少了一份而没人发现」是这条路最凶的失败；
- 扫描件不许走「整份 PDF 直发」（直发一次只挂得上一份，走了它那份内容会凭空消失）；
- 一次只对一份的那几种转换（转 DXF / 转图片）要**说清楚**，不许静默挑一份就转。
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


def _txt(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    return path


def _blank_pdf(path: Path) -> Path:
    """一页**没有文字层**的 PDF = 扫描件那一档（只画一个方框）。"""
    reportlab = pytest.importorskip("reportlab")
    assert reportlab
    from reportlab.pdfgen import canvas

    c = canvas.Canvas(str(path))
    c.rect(100, 100, 200, 200, stroke=1, fill=0)
    c.showPage()
    c.save()
    return path


# ---------------------------------------------------------------- 读：并成一份

def test_several_files_become_one_content_with_their_names_on_them(tmp_path) -> None:
    """每一份都要标出处——产物拿到手里，人得分得清哪一段来自哪份单据。"""
    from bll.formats.content import read_contents

    a = _txt(tmp_path / "甲料单.txt", "编号 BL-01 高 1200")
    b = _txt(tmp_path / "乙合同.txt", "合同号 JX2026")
    got = read_contents([a, b])
    assert got.ok and got.kind == "multi"
    assert "甲料单.txt" in got.text and "乙合同.txt" in got.text
    assert "BL-01" in got.text and "JX2026" in got.text
    assert "第 1 份 / 共 2 份" in got.text and "第 2 份 / 共 2 份" in got.text
    assert "2 份文件" in got.note


def test_a_file_that_cannot_be_read_is_named_not_dropped(tmp_path) -> None:
    """**「少了一份而没人发现」是这条路最凶的失败**：读不出来的那份要点名。"""
    from bll.formats.content import read_contents

    a = _txt(tmp_path / "好的.txt", "有字")
    bad = tmp_path / "坏的.bin"
    bad.write_bytes(b"\x00\x01\x02\x03\x04\x05\x06\x07")
    got = read_contents([a, bad])
    assert got.ok, "还有一份是好的，不能整趟判成失败"
    assert any("坏的.bin" in f for f in got.flags), got.flags
    assert "1 份没读出来" in got.note


def test_all_unreadable_is_not_reported_as_success(tmp_path) -> None:
    from bll.formats.content import read_contents

    bad1 = tmp_path / "一.bin"
    bad2 = tmp_path / "二.bin"
    for b in (bad1, bad2):
        b.write_bytes(b"\x00\x01\x02\x03\x04\x05\x06\x07")
    got = read_contents([bad1, bad2])
    assert not got.ok
    assert "一.bin" in got.note and "二.bin" in got.note


def test_one_file_behaves_exactly_as_before(tmp_path) -> None:
    """只有一份时**原样退回单份那条路**（含整份 PDF 直发），行为逐字不变。"""
    from bll.formats.content import read_content, read_contents

    a = _txt(tmp_path / "一份.txt", "就这一份")
    one = read_content(a)
    same = read_contents([a])
    assert (same.ok, same.kind, same.text, same.note) == (one.ok, one.kind, one.text, one.note)


def test_images_together_leave_the_text_empty_so_they_still_get_read(tmp_path) -> None:
    """**两张图片并起来，正文必须还是空的。**

    2026-09-20 用户：「我放进了两张图片，结果没法一起提取文字，也没法一起转成 excel，
    出的文件全是空，一个字都没读出来，反而是分别放进去还能读。」
    病根在这儿：合并时给「没有电子文字」的那几份往 `text` 里塞了一句
    「（这一份没有可读的电子文字：…）」当占位——**那句话本身就是文字**，
    于是 `is_visual` 变成假、抄字那一步早退，模型收到的就是那两句占位话。
    单张能读，正因为一份时根本不走合并这条路。
    """
    from PIL import Image

    from bll.formats.content import read_contents

    a, b = tmp_path / "一.png", tmp_path / "二.png"
    for p in (a, b):
        Image.new("RGB", (60, 40), "white").save(p)
    got = read_contents([a, b])
    assert got.ok and len(got.images) == 2
    assert got.text.strip() == "", f"图片并起来不该有正文：{got.text!r}"
    assert got.is_visual, "这样才轮得到视觉模型去抄字"
    # 没有电子文字这件事要说在明处，只是不该塞进正文
    assert any("没有可读的电子文字" in f for f in got.flags), got.flags


def test_a_photo_mixed_with_a_text_file_is_not_silently_dropped(tmp_path, monkeypatch) -> None:
    """一份有文字的 + 一张照片：**照片那一半不许被静默丢掉**。

    抄字那一步原先的判据是「有没有文字」——混着的时候正文是那份文字文件的，
    于是照片一个字都没进来，而产物还照样说「文字是从文件里直接抽出来的」。
    判据改成「有没有图」。
    """
    from PIL import Image

    import bll.formats.ai_convert as mod
    from bll.formats.content import read_contents

    txt = tmp_path / "说明.txt"
    txt.write_text("电子文字那一半", encoding="utf-8")
    png = tmp_path / "照片.png"
    Image.new("RGB", (60, 40), "white").save(png)

    # 抄字那一步走 `_ask_vision_x`（2026-10-04 起多交一格「没成是不是一时的」，收件箱分「一时没读成」要用）
    monkeypatch.setattr(mod, "_ask_vision_x",
                        lambda *a, **k: ({"text": "图上抄下来的那一半"}, "", False))
    got = mod.extract_text(read_contents([txt, png]))
    assert got.ok
    assert "电子文字那一半" in got.text, "本来就有的文字不许丢"
    assert "图上抄下来的那一半" in got.text, "照片那一半也要在"
    assert got.needs_review, "里面有模型认的字，恒需人核"


def test_a_scan_in_a_group_does_not_vanish_into_direct_send(tmp_path) -> None:
    """**扫描件不许走「整份 PDF 直发」**。

    直发一次只挂得上一份：走了直发的那一份内容既不在 `text` 里也不在 `images` 里，
    几份并起来时它等于凭空消失，而且一句话都不会说。关掉之后它回落到现成的
    「扫描页渲染成图」，图能并、也说得清。
    """
    pytest.importorskip("pypdfium2")
    from bll.formats.content import read_content, read_contents

    scan = _blank_pdf(tmp_path / "扫描件.pdf")
    alone = read_content(scan)
    if alone.raw_pdf is None:                       # 配置里把直发关了，这条就没得验
        pytest.skip("这台机器的 config 把整份直发关掉了")
    a = _txt(tmp_path / "另一份.txt", "有字")
    both = read_contents([a, scan])
    assert both.raw_pdf is None, "几份一起转的时候不许走整份直发"
    assert both.images, "那一份要回落成渲染出来的页面图，不能什么都不剩"


# ---------------------------------------------------------------- 产物上的「来源」

def test_the_source_line_lists_every_file(tmp_path) -> None:
    """只写第一份的名字，等于产物上说「来源：A」而里面并着 B 和 C——那是假话。"""
    from bll.formats.any_export import _paths_of, _src_label, _src_stem  # noqa: PLC2701

    a, b = tmp_path / "甲.txt", tmp_path / "乙.txt"
    assert _src_label(a) == "甲.txt"
    said = _src_label([a, b])
    assert "甲.txt" in said and "乙.txt" in said and "2 份文件" in said
    assert _src_stem([a, b]) == "甲等2份"
    # 一条路径本身就是可迭代的：照 isinstance(src, Iterable) 判会把它拆成一串单字符
    assert _paths_of(str(a)) == [Path(str(a))]
    assert _paths_of(a) == [Path(str(a))]


# ---------------------------------------------------------------- 界面

@pytest.fixture
def page():
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    from activity.format_activity import FormatActivity

    p = FormatActivity()
    p._exec_dialogs = False        # noqa: SLF001
    p.refresh()
    return p


def test_the_content_exports_get_every_file(page, tmp_path, monkeypatch) -> None:
    """「提取文字」与「转 Excel / PDF / Word」要拿到**框里全部**文件。"""
    sent = {}

    def fake_run(fn, label, *, multi=False, **kw):
        sent["multi"] = multi
        sent["src"] = page._all_sources() if multi else page._source_path   # noqa: SLF001

    monkeypatch.setattr(page, "_run_export", fake_run)
    a = _txt(tmp_path / "甲.txt", "一")
    b = _txt(tmp_path / "乙.txt", "二")
    page.open_paths([str(a), str(b)])
    wait_workers(page)

    page._export_text()                                          # noqa: SLF001
    assert sent["multi"] is True
    assert sent["src"] == [str(a), str(b)]

    page._export_content("xlsx", "")                             # noqa: SLF001
    assert sent["multi"] is True
    assert sent["src"] == [str(a), str(b)]


def test_one_at_a_time_targets_say_so_instead_of_picking_one(page, tmp_path) -> None:
    """转 DXF / 转图片是「一份图对一份产物」，几份并不起来。

    **静默挑一份转是最糟的**：出来的东西和框里摆着的不是一回事，而人不会知道转的是哪份。
    所以拦下来并说原因（几份、一次只转一份）；2026-09-28 铁律 12 起不再接「点一下框选
    「清空这个框」…」那句怎么办。
    """
    a = _txt(tmp_path / "甲.txt", "一")
    b = _txt(tmp_path / "乙.txt", "二")
    page.open_paths([str(a), str(b)])
    wait_workers(page)
    for target in ("dxf", "image"):
        why = page._convert_blocked(target)                      # noqa: SLF001
        assert "2 份" in why and "一次只转一份" in why, (target, why)
        assert "清空这个框" not in why, (target, why)
    assert page._convert_blocked("text") == ""                   # noqa: SLF001


def test_several_files_stop_the_scan_table_shortcut(page, tmp_path) -> None:
    """料单表是从**某一份**文件里识别出来的。

    框里还有别的文件时拿它去摆表，就等于把另外几份整份丢掉，而产物上一个字都不说。
    多份一律走内容那条路（它会把每一份都读进去并标明出处）。
    """
    from bll.parsers.scan_table import ScanRow, ScanTable

    a = _txt(tmp_path / "甲.txt", "一")
    b = _txt(tmp_path / "乙.txt", "二")
    page.open_paths([str(a), str(b)])
    wait_workers(page)
    page._table_data = ScanTable(rows=[ScanRow(index=0, selected=True)])     # noqa: SLF001

    went = []
    page._export_content = lambda target, option: went.append("内容路")       # noqa: SLF001
    page._export_xlsx = lambda: went.append("料单表")                         # noqa: SLF001
    page._fmt_combo.setCurrentIndex(page._fmt_combo.findData("xlsx"))        # noqa: SLF001
    page._on_confirm()                                                       # noqa: SLF001
    assert went == ["内容路"], went
