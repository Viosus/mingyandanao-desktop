"""对话里把做好的文件交到用户手里（离屏，2026-09-20 用户那一条的后半句）。

用户原话的后半句是「**并且可以在会话中给到用户加工好的文件**」。在此之前转格式那几条
出口只在工具结果里留一句「已导出到 <路径>」——而 2026-09-15 起「打开导出目录」那一族
按钮全删了，用户拿着那句话**没有任何办法打开它**。

锁三条：
- 工具产出文件 → 消息流里真的多出一张能点「打开」的卡片；
- 卡片点下去走的是打开那份文件，不是开一个目录（本机盘的接口已经全弃用了）；
- **确认卡片要显示执行结果**：原先点完「确认执行」它永远停在「执行中…」，
  干成没干成一个字都没有，而转格式正是走这条路的。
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

from ui.widgets.chat_bubbles import ConfirmCard  # noqa: E402
from ui.widgets.file_drop import FileResultCard  # noqa: E402

_app = QApplication.instance() or QApplication([])


def _cards(page) -> list:
    layout = page._messages  # noqa: SLF001
    return [layout.itemAt(i).widget() for i in range(layout.count())
            if isinstance(layout.itemAt(i).widget(), FileResultCard)]


def _page(tmp_path):
    from activity.chat_activity import ChatActivity
    from bll.store import db

    db.connect(str(tmp_path / "c.db")).close()
    return ChatActivity()


def test_a_produced_file_shows_up_as_a_card_you_can_open(tmp_path):
    page = _page(tmp_path)
    out = tmp_path / "山东冠鲁_加工承揽合同.xlsx"
    out.write_text("x", encoding="utf-8")

    page._on_file_ready({"file_id": 7, "name": out.name, "path": str(out),  # noqa: SLF001
                         "note": "已按《加工承揽合同》的版式出好。"})

    from PySide6.QtWidgets import QLabel

    cards = _cards(page)
    assert len(cards) == 1
    said = "\n".join(lab.text() for lab in cards[0].findChildren(QLabel))
    assert out.name in said                       # 人得看得出这是哪一份
    assert "加工承揽合同" in said                  # 以及它是怎么来的
    assert cards[0]._open_btn.text() == "打开"     # noqa: SLF001


def test_the_card_opens_that_very_file_not_a_folder(tmp_path, monkeypatch):
    out = tmp_path / "产物.xlsx"
    out.write_text("x", encoding="utf-8")
    opened: list[str] = []
    import bll.files_open as files_open

    monkeypatch.setattr(files_open, "open_file",
                        lambda p: (opened.append(str(p)) or (True, f"已用电脑上的程序打开 {Path(p).name}")))
    card = FileResultCard(out.name, "说明", file_id=7, path=str(out))

    said = card._open()                                          # noqa: SLF001

    assert opened == [str(out)]
    assert "已用电脑上的程序打开" in said


def test_a_vanished_file_falls_back_to_fetching_it_by_id(tmp_path, monkeypatch):
    """产物在本机没了（换台机器、清过缓存）就按 file_id 从云端取回——不猜别的路径。"""
    import bll.files_open as files_open

    back = tmp_path / "取回来的.xlsx"
    back.write_text("x", encoding="utf-8")
    monkeypatch.setattr(files_open, "local_path_for", lambda fid: (str(back), ""))
    monkeypatch.setattr(files_open, "open_file", lambda p: (True, f"已打开 {Path(p).name}"))
    card = FileResultCard("没了.xlsx", "", file_id=7, path=str(tmp_path / "早就没了.xlsx"))

    assert "取回来的.xlsx" in card._open()                        # noqa: SLF001


def test_no_id_and_no_file_says_so_instead_of_guessing(tmp_path):
    card = FileResultCard("没了.xlsx", "", file_id=None, path=str(tmp_path / "没了.xlsx"))

    said = card._open()                                          # noqa: SLF001

    assert "已经不在了" in said and "编号" in said


def test_the_confirm_card_finally_shows_what_happened(tmp_path):
    """写操作没有工具条（确认卡片把它替下去了），结果要写回卡片。"""
    page = _page(tmp_path)
    card = ConfirmCard("convert_file", "转格式", '{"target": "excel"}')
    page._add(card)                                              # noqa: SLF001
    page._last_confirm_card = card                               # noqa: SLF001

    page._on_tool_result({"name": "convert_file",                # noqa: SLF001
                          "result": "已按《订单》的版式出好：28 行。"})

    assert "已按《订单》的版式出好" in card._state.text()          # noqa: SLF001
    assert page._last_confirm_card is None                       # noqa: SLF001
