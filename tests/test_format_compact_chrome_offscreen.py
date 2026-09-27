"""眼睛的整理小窗只留功能、不留说明文字（2026-09-27 用户拍板，第二轮 S6 #16，与 #10 同一条）。

拍板原话的口径：小窗里只摆功能；纯说明的文字删掉；为什么转不了 / 转出来什么这类话留一句短的，
写在提示条或悬停提示里。落成 `FormatActivity.set_compact_chrome(on)` 一副面孔，眼睛小窗借完
那几件开它、还回去之前关它。

锁住的是：
1. 开着时两个文件框里那句「把文件拖到这里…」藏起来、话挪进框的悬停提示（原来的悬停提示还在，
   不是被换掉）；「转成什么格式」那行标题**留着**（复核抓到：提示条上那几句「在「转成什么格式」里选…」
   指的就是它，藏了就指着一个不存在的东西——它是功能标签，同「导出 Excel 的格式」那行）；
2. 提示条上的闲话（`_IDLE_HINT`）不摆，挪进「确认转换」能点时的悬停提示；
3. **「按钮灰着要说为什么」一个字没松**：框空着、或放了转不了的文件，那句为什么照旧写在提示条上；
4. 关掉时逐项放回：框里那句、框的悬停提示原文、提示条上的闲话（提示条上没别的话时）；
5. 同一个值调两次是空操作，借走前后调都行；
6. 页面级：眼睛小窗开整理那一页就进这副面孔（小窗自己的 `_note` 一个字不写），收起（含 Alt+F4）就恢复；
7. 没有为此多套一层 QScrollArea；新加的悬停文字守纯文字铁律；
8. `CheckDropBox.set_hint_visible`：藏着时不管框空不空那一行都不摆、悬停提示带着那句话；放回来时恢复。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import QCoreApplication, QEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QScrollArea  # noqa: E402

_app = QApplication.instance() or QApplication([])

#: 这一条用例建的主窗口（跑完由下面那个 fixture 关掉，同 `test_eye_dock_offscreen`）
_OPEN: list = []


@pytest.fixture(autouse=True)
def _close_windows():
    yield
    while _OPEN:
        win = _OPEN.pop()
        try:
            win.close()
        except RuntimeError:
            pass
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


@pytest.fixture
def page():
    from activity.format_activity import FormatActivity

    p = FormatActivity()
    p._exec_dialogs = False        # noqa: SLF001
    yield p
    p.deleteLater()
    _app.processEvents()


def _txt(tmp_path, name: str = "下单资料.txt") -> str:
    p = tmp_path / name
    p.write_text("这是一份下单资料\n编号 C001 6451x1782 2 片\n", encoding="utf-8")
    return str(p)


def _pick_target(page, key: str) -> None:
    combo = page._fmt_combo                                  # noqa: SLF001
    i = combo.findData(key)
    assert i >= 0, key
    combo.setCurrentIndex(i)


def _win(monkeypatch):
    """一条用例一扇主窗口，先走自检那份隔离（验证动作不碰生产库、不联网）。

    `_isolate_db_for_selftest` 直接改模块全局，照 `test_p8a_registration_offscreen` 的做法先把
    那几处登记给 monkeypatch，测完原样放回、不漏到别的用例。
    """
    import main
    from activity.main_window import MainWindow
    import bll.config as cfg
    from bll.store import db

    for mod, name in ((cfg, "user_config_dir"), (db, "default_db_path"), (db, "load_db_config")):
        monkeypatch.setattr(mod, name, getattr(mod, name))
    main._isolate_db_for_selftest()                          # noqa: SLF001
    win = MainWindow()
    win.resize(1440, 900)
    win.show()
    _app.processEvents()
    _OPEN.append(win)
    return win


# ---------------------------------------------------------------- 页面这一侧


def test_compact_keeps_the_caption_but_hides_the_box_hint(page) -> None:
    from activity.format_activity import _PURPOSE_TEXT

    box = page._src_box                                      # noqa: SLF001
    caption = page._fmt_caption                              # noqa: SLF001
    assert caption.objectName() == "_fmt_caption"
    assert caption.text() == "转成什么格式"
    assert not caption.isHidden() and not box._hint.isHidden()     # noqa: SLF001
    sentence = box._hint.text()                              # noqa: SLF001

    page.set_compact_chrome(True)
    assert not caption.isHidden(), "「转成什么格式」是功能标签，小窗那副面孔下也要留着（提示条上那几句指的就是它）"
    assert box._hint.isHidden(), "框里那句「把文件拖到这里…」还摆着"      # noqa: SLF001
    tip = box.toolTip()
    assert sentence.strip() in tip, "藏起来的那句话没挪进框的悬停提示"
    assert _PURPOSE_TEXT in tip, "框原来那段悬停提示被换掉了，不是接上"
    assert not box.hint_visible()


def test_compact_moves_the_idle_sentence_into_the_confirm_tooltip(page, tmp_path) -> None:
    from activity.format_activity import FormatActivity

    idle = FormatActivity._IDLE_HINT                         # noqa: SLF001
    assert page._hint.text() == idle                         # noqa: SLF001
    page.set_compact_chrome(True)
    assert idle not in page._hint.text(), "小窗那副面孔下提示条不该摆闲话"     # noqa: SLF001
    # 按钮灰着（框里没文件）：悬停提示是为什么灰，闲话不能把它顶掉
    assert not page._confirm_btn.isEnabled()                 # noqa: SLF001
    assert idle not in page._confirm_btn.toolTip()           # noqa: SLF001
    assert "框里还没有文件" in page._confirm_btn.toolTip()    # noqa: SLF001

    page.open_path(_txt(tmp_path))
    _pick_target(page, "xlsx")
    assert page._confirm_btn.isEnabled(), page._confirm_btn.toolTip()   # noqa: SLF001
    tip = page._confirm_btn.toolTip()                        # noqa: SLF001
    assert idle in tip, "按钮能点了，闲话该在它的悬停提示里"
    assert "整理成一张表" in tip, "这一种转法原来那句说明不能因为接了闲话就丢"
    assert idle not in page._hint.text()                     # noqa: SLF001


def test_a_blocking_reason_still_shows_on_the_hint_in_compact_mode(page, tmp_path) -> None:
    """「按钮灰着要说为什么」这条在小窗里一个字没松——闲话收掉了，为什么灰的那句得有地方说。"""
    page.set_compact_chrome(True)
    said = page._hint.text().strip()                         # noqa: SLF001
    assert said, "框空着、按钮灰着，提示条上却什么都不说"
    assert "框里还没有文件" in said
    assert said == page._confirm_btn.toolTip().strip()       # noqa: SLF001

    # 放了文件却转不了（txt 出不了 DXF）：那句为什么照旧写在提示条上
    page.open_path(_txt(tmp_path))
    _pick_target(page, "dxf")
    assert not page._confirm_btn.isEnabled()                 # noqa: SLF001
    why = page._confirm_btn.toolTip().strip()                # noqa: SLF001
    assert why and page._hint.text().strip() == why          # noqa: SLF001


def test_compact_does_not_bury_a_result_that_was_just_said(page) -> None:
    """框空着时只在提示条空着才写那句为什么——刚说的结果（空白表拿掉了、规则存好了）不能被盖掉。"""
    page.set_compact_chrome(True)
    page._hint.setText("转换规则已经存好了，下一次转换就按新的来。")   # noqa: SLF001
    page._sync_convert_choices()                             # noqa: SLF001
    assert page._hint.text().startswith("转换规则已经存好了")   # noqa: SLF001


def test_restore_brings_the_caption_hint_tooltip_and_idle_text_back(page, tmp_path) -> None:
    from activity.format_activity import _PURPOSE_TEXT, FormatActivity

    idle = FormatActivity._IDLE_HINT                         # noqa: SLF001
    box = page._src_box                                      # noqa: SLF001
    page.set_compact_chrome(True)
    page.set_compact_chrome(False)
    assert not page._fmt_caption.isHidden()                  # noqa: SLF001
    assert not box._hint.isHidden() and box.hint_visible()   # noqa: SLF001
    assert box.toolTip() == _PURPOSE_TEXT, "框的悬停提示没恢复成原文"
    assert page._hint.text() == idle, "提示条上什么都没有的话闲话得放回来"   # noqa: SLF001

    # 放了文件、能点：悬停提示不再带闲话，只剩这一种转法的说明
    page.open_path(_txt(tmp_path))
    _pick_target(page, "xlsx")
    page.set_compact_chrome(True)
    assert idle in page._confirm_btn.toolTip()               # noqa: SLF001
    page.set_compact_chrome(False)
    assert idle not in page._confirm_btn.toolTip()           # noqa: SLF001
    assert "整理成一张表" in page._confirm_btn.toolTip()      # noqa: SLF001
    # 提示条上此刻是「已收进框」那句结果，关掉小窗面孔不许把它换成闲话
    assert "已收进" in page._hint.text()                      # noqa: SLF001


def test_restore_keeps_a_real_blocking_reason_on_the_hint(page, tmp_path) -> None:
    """放了文件却转不了：整页上那句为什么一样要说，关掉小窗面孔不许把它换成闲话。"""
    page.open_path(_txt(tmp_path))
    _pick_target(page, "dxf")
    page.set_compact_chrome(True)
    why = page._hint.text()                                  # noqa: SLF001
    page.set_compact_chrome(False)
    assert page._hint.text() == why                          # noqa: SLF001


def test_double_calls_are_idempotent(page) -> None:
    from activity.format_activity import _PURPOSE_TEXT, FormatActivity

    box = page._src_box                                      # noqa: SLF001
    page.set_compact_chrome(True)
    tip_once = box.toolTip()
    page.set_compact_chrome(True)
    assert box.toolTip() == tip_once, "开两次把那句话接了两遍"
    assert not page._fmt_caption.isHidden() and box._hint.isHidden()   # noqa: SLF001
    page.set_compact_chrome(False)
    page.set_compact_chrome(False)
    assert box.toolTip() == _PURPOSE_TEXT
    assert not page._fmt_caption.isHidden() and not box._hint.isHidden()   # noqa: SLF001
    assert page._hint.text() == FormatActivity._IDLE_HINT    # noqa: SLF001


def test_compact_adds_no_scroll_area_and_its_text_is_plain(page, tmp_path) -> None:
    from tests.test_plain_text_ui import _offenders, _visible_texts

    before = len(page.findChildren(QScrollArea))
    page.set_compact_chrome(True)
    page.open_path(_txt(tmp_path))
    _pick_target(page, "xlsx")
    assert len(page.findChildren(QScrollArea)) == before, "为这副面孔多套了一层滚动区"
    bad = _offenders(_visible_texts(page))
    assert not bad, "\n".join(bad)


# ---------------------------------------------------------------- 眼睛小窗那一侧


def test_opening_the_format_dock_sets_compact_and_closing_restores(monkeypatch) -> None:
    from activity.format_activity import _PURPOSE_TEXT, FormatActivity

    win = _win(monkeypatch)
    page = win._pages["format"]                              # noqa: SLF001
    page._exec_dialogs = False                               # noqa: SLF001
    idle = FormatActivity._IDLE_HINT                         # noqa: SLF001
    assert page._hint.text() == idle                         # noqa: SLF001

    win._dock.open_for("format", win._eye)                   # noqa: SLF001
    assert win._dock.current_key() == "format"               # noqa: SLF001
    assert page._compact                                     # noqa: SLF001
    assert not page._fmt_caption.isHidden()                  # noqa: SLF001
    assert page._src_box._hint.isHidden()                    # noqa: SLF001
    assert idle not in page._hint.text()                     # noqa: SLF001
    assert "框里还没有文件" in page._hint.text(), "小窗里按钮灰着，为什么灰的那句没说"   # noqa: SLF001
    # 小窗自己的那一行对整理页一个字不写——页面那条提示条借来了，两条不抢话
    assert win._dock._note.isHidden() and not win._dock._note.text()   # noqa: SLF001

    win._dock.close_dock()                                   # noqa: SLF001
    assert not page._compact                                 # noqa: SLF001
    assert not page._fmt_caption.isHidden()                  # noqa: SLF001
    assert not page._src_box._hint.isHidden()                # noqa: SLF001
    assert page._src_box.toolTip() == _PURPOSE_TEXT          # noqa: SLF001
    assert page._hint.text() == idle                         # noqa: SLF001


def test_alt_f4_on_the_dock_also_restores_the_chrome(monkeypatch) -> None:
    win = _win(monkeypatch)
    page = win._pages["format"]                              # noqa: SLF001
    win._dock.open_for("format", win._eye)                   # noqa: SLF001
    assert page._compact                                     # noqa: SLF001
    win._dock.close()                                        # noqa: SLF001
    assert win._dock.current_key() == ""                     # noqa: SLF001
    assert not page._compact and not page._fmt_caption.isHidden()   # noqa: SLF001


def test_opening_the_dock_twice_in_a_row_keeps_the_page_restorable(monkeypatch) -> None:
    """开、收、再开、再收：每一次收都回到整页那副面孔，框的悬停提示不越接越长。"""
    from activity.format_activity import _PURPOSE_TEXT

    win = _win(monkeypatch)
    page = win._pages["format"]                              # noqa: SLF001
    for _ in range(2):
        win._dock.open_for("format", win._eye)               # noqa: SLF001
        assert page._compact                                 # noqa: SLF001
        win._dock.close_dock()                               # noqa: SLF001
        assert not page._compact                             # noqa: SLF001
        assert page._src_box.toolTip() == _PURPOSE_TEXT      # noqa: SLF001


# ---------------------------------------------------------------- CheckDropBox 那一件


def test_check_drop_box_set_hint_visible(tmp_path) -> None:
    from ui.widgets.check_drop_box import CheckDropBox

    box = CheckDropBox("要转的文件", empty_hint="把文件拖到这里\n或者点一下这个框")
    box.setToolTip("这一页能做三类事。")
    assert box.hint_visible() and not box._hint.isHidden()   # noqa: SLF001

    box.set_hint_visible(False)
    assert not box.hint_visible()
    assert box._hint.isHidden(), "藏了却还摆着"              # noqa: SLF001
    assert "把文件拖到这里" in box.toolTip() and "这一页能做三类事" in box.toolTip()

    # 框里放了又拿掉：`set_result` / `_show_empty` 那几处不许把它放回来
    p = tmp_path / "a.txt"
    p.write_text("x", encoding="utf-8")
    box.add_paths([str(p)])
    assert box._hint.isHidden()                              # noqa: SLF001
    box.set_result("1 份文件", [(str(p), "文本")])
    assert box._hint.isHidden()                              # noqa: SLF001
    ok, _ = box.remove_path(str(p))
    assert ok and not box.paths()
    assert box._hint.isHidden(), "框空了，藏着的那句话又冒出来了"   # noqa: SLF001
    box.clear_files()
    assert box._hint.isHidden()                              # noqa: SLF001

    box.set_hint_visible(True)
    assert box.hint_visible() and not box._hint.isHidden()   # noqa: SLF001
    assert box.toolTip() == "这一页能做三类事。", "悬停提示没恢复成原文"
    # 框里有文件时那句话本来就藏着，放行也不改这一点
    box.add_paths([str(p)])
    assert box._hint.isHidden()                              # noqa: SLF001
    box.set_hint_visible(True)
    assert box._hint.isHidden()                              # noqa: SLF001


def test_check_drop_box_without_a_tooltip_carries_just_the_sentence() -> None:
    from ui.widgets.check_drop_box import CheckDropBox

    box = CheckDropBox("核对框 1")
    sentence = box._hint.text()                              # noqa: SLF001
    box.set_hint_visible(False)
    assert box.toolTip() == sentence.strip()
    box.set_hint_visible(True)
    assert box.toolTip() == ""


# ================================================================ 复核补的（2026-09-27）

def test_idle_text_is_empty_in_compact_mode(page) -> None:
    assert page._idle_text() == page._IDLE_HINT              # noqa: SLF001
    page.set_compact_chrome(True)
    assert page._idle_text() == ""                           # noqa: SLF001
    page.set_compact_chrome(False)
    assert page._idle_text() == page._IDLE_HINT              # noqa: SLF001


def test_removing_the_last_file_in_compact_mode_says_why_not_blank(page, tmp_path) -> None:
    """小窗那副面孔下框空了：闲话不摆，但按钮灰着的原因得有地方说——提示条不许一片空白。"""
    p = _txt(tmp_path)
    page._src_box.add_paths([p])                             # noqa: SLF001
    page.set_compact_chrome(True)
    ok, _ = page._src_box.remove_path(p)                     # noqa: SLF001
    assert ok
    said = page._hint.text().strip()                         # noqa: SLF001
    assert said and said != page._IDLE_HINT, said            # noqa: SLF001


def test_the_blank_form_box_hint_is_hidden_in_compact_mode_too(page) -> None:
    tpl = page._tpl_box                                      # noqa: SLF001
    assert tpl.hint_visible() is True
    page.set_compact_chrome(True)
    assert tpl.hint_visible() is False
    page.set_compact_chrome(False)
    assert tpl.hint_visible() is True


def test_set_hint_visible_is_idempotent_and_the_tooltip_does_not_grow(page) -> None:
    box = page._src_box                                      # noqa: SLF001
    base = box.toolTip()
    box.set_hint_visible(False)
    once = box.toolTip()
    box.set_hint_visible(False)
    assert box.toolTip() == once, "同一个值调两次不是空操作：悬停越接越长"
    box.set_hint_visible(True)
    box.set_hint_visible(True)
    assert box.toolTip() == base


def test_switching_back_to_an_allowed_target_clears_the_stale_blocked_reason(page, tmp_path) -> None:
    """老毛病（复核抓到）：文本文件放着，目标切到转不了的 DXF 提示条说「转不了」，再切回转 Excel
    按钮亮了、那句「转不了」还挂着。现在换回闲话。"""
    p = _txt(tmp_path)
    page._src_box.add_paths([p])                             # noqa: SLF001
    _pick_target(page, "dxf")
    blocked = page._hint.text().strip()                      # noqa: SLF001
    assert blocked and blocked != page._IDLE_HINT            # noqa: SLF001
    _pick_target(page, "xlsx")
    assert page._hint.text() == page._IDLE_HINT              # noqa: SLF001


def test_clearing_the_box_during_a_conversion_keeps_the_progress_line(page, tmp_path, monkeypatch) -> None:
    p = _txt(tmp_path)
    page._src_box.add_paths([p])                             # noqa: SLF001
    page.set_compact_chrome(True)
    monkeypatch.setattr(page, "_workers", lambda: [object()])
    page._hint.setText("正在转换……")                          # noqa: SLF001
    page._src_box.remove_path(p)                             # noqa: SLF001
    assert page._hint.text() == "正在转换……", "转换还在跑，框空了不许把进度那行抹成空白"   # noqa: SLF001
