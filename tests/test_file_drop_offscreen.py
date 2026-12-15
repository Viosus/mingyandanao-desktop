"""文件投放的界面部分（离屏）。

用户反馈第 2 条：「会话里需要能直接放入文件，放入文件需要有两个选项，一个是
直接放入，一个是打开已经联通的客户数据库/文件夹」。

锁三条：
- 拖进来 **不等于** 自动解析入库——2026-12-13 起放进来就登记上云（用户：「放进去就默认让ai读了，不需要用户去确认，
  也不需要确认要不要存进哪一个库」），只登记、不解析、不挂单；
- 扫描件 / 图片照旧不自动解析（卡片上的「解析入库」键随之撤了，判据 `chat_text.can_parse` 网页版照用）；
- 用户拖的文件**不套 AI 确认卡片**（那是给模型发起的写操作用的）。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from ui.widgets.file_drop import FileDropCard, describe_file  # noqa: E402

_app = QApplication.instance() or QApplication([])

# 2026-10-04 起卡片按内容判档（formats.sniff）：真 xls 的目录里有 Workbook 流名，假件也得带上
_XLS = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 64 + "Workbook".encode("utf-16-le")
_PDF_SCAN = b"%PDF-1.4\n" + b"\x00" * 64
_PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


def test_card_shows_what_it_thinks_the_file_is(tmp_path):
    f = tmp_path / "26.8.13歇甲庄村料单.xls"
    f.write_bytes(_XLS)
    card = FileDropCard(str(f))
    assert "料单.xls" in card._name.text() if hasattr(card, "_name") else True  # noqa: SLF001
    fmt, kind, detail = describe_file(f)
    assert fmt == "xls" and kind == "material_list"
    assert "料单" in detail


def test_unknown_document_says_so_not_guesses(tmp_path):
    """看不出是什么单据就直说（铁律 3）。"""
    f = tmp_path / "随便起的名字.xls"
    f.write_bytes(_XLS)
    _fmt, kind, detail = describe_file(f)
    assert kind == "unknown"
    assert "看不出" in detail


def test_scan_and_image_cannot_be_parsed(tmp_path):
    """**闸门**：扫描件与图片不能解析入库（`chat_text.can_parse`，网页版的「解析入库」照它灰着）。

    2026-09-28 铁律 12：判读那一行不再接「……人工录入」那句说明；判读只剩数据（格式 · 文件名看着像什么 · 大小）。"""
    from bll.widgets.chat_text import can_parse

    for name, data in (("回传合同.pdf", _PDF_SCAN), ("手绘草图.png", _PNG)):
        f = tmp_path / name
        f.write_bytes(data)
        fmt, _kind, detail = describe_file(f)
        assert can_parse(fmt) is False, name
        assert "人工录入" not in detail and "点「" not in detail, detail
    f = tmp_path / "料单.xls"
    f.write_bytes(_XLS)
    assert can_parse(describe_file(f)[0]) is True


def test_card_shows_result_afterwards(tmp_path):
    f = tmp_path / "料单.xls"
    f.write_bytes(_XLS)
    card = FileDropCard(str(f))
    card.set_result("已登记档案，文件编号 #5。")
    labels = [w.text() for w in card.findChildren(type(card._status))]          # noqa: SLF001
    assert "已登记档案，文件编号 #5。" in labels and not card._status.isHidden()  # noqa: SLF001


def _temp_db(tmp_path, monkeypatch):
    from bll.store import db as db_mod

    db_path = str(tmp_path / "t.db")
    db_mod.connect(db_path).close()
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(db_path))
    return lambda: real(db_path)


def test_dropping_a_file_registers_it_but_never_parses(tmp_path, monkeypatch):
    """放进来就登记上云（2026-12-13），真的只登记，不产业务数据、不挂单；卡片最下面一行是结果。"""
    open_db = _temp_db(tmp_path, monkeypatch)
    from bll.sources import importer

    monkeypatch.setattr(importer, "_archive_root", lambda: tmp_path / "archive")

    f = tmp_path / "料单.xls"
    f.write_bytes(_XLS)
    before = f.read_bytes()

    from activity.chat_activity import ChatActivity

    page = ChatActivity()
    page.offer_files([str(f)])

    assert f.read_bytes() == before
    conn = open_db()
    assert conn.execute("SELECT COUNT(*) FROM files").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM material_lines").fetchone()[0] == 0
    conn.close()
    card = page.findChildren(FileDropCard)[-1]
    assert "#" in card._status.text()                       # noqa: SLF001 - 结果里有编号（卡片放进来就建好、藏着）
    assert not page._register_queue and not page._register_busy   # noqa: SLF001 - 放完了


def test_the_file_button_picks_from_disk_and_the_banner_is_gone(monkeypatch):
    """2026-09-15「所有链接本地盘的接口全都弃用」：对话页「文件」不再翻已链接的客户文件夹
    （SourcePicker 整个删了），改成从电脑上当场选；那行「还没有链接客户资料文件夹」的常驻
    小字（用户反馈第 10 条）随功能一起下线。当场选的文件仍走 offer_files → 卡片 → 登记上云。
    """
    from PySide6.QtWidgets import QFileDialog

    from activity.chat_activity import ChatActivity

    page = ChatActivity()
    assert not hasattr(page, "_banner") and not hasattr(page, "refresh_banner")
    assert not hasattr(page, "_pick_from_sources")
    import ui.widgets.file_drop as file_drop

    assert not hasattr(file_drop, "SourcePicker")

    offered: list[list[str]] = []
    monkeypatch.setattr(page, "offer_files", offered.append)
    monkeypatch.setattr(QFileDialog, "getOpenFileNames",
                        staticmethod(lambda *a, **k: (["C:/x/料单.xls"], "")))
    page._exec_dialogs = False                              # noqa: SLF001 - 离屏：不弹
    page._pick_from_disk()                                  # noqa: SLF001
    assert offered == [], "_exec_dialogs=False 时不该弹对话框"
    page._exec_dialogs = True                               # noqa: SLF001
    page._pick_from_disk()                                  # noqa: SLF001
    assert offered == [["C:/x/料单.xls"]]
