"""眼睛的整理小窗那副面孔，与 2026-09-28 铁律 12 之后的整页面孔一样干净。

由来两段：
- 2026-09-27 用户拍板 #16（与 #10 同一条）：小窗里只摆功能，纯说明的文字删掉——当时落成
  `FormatActivity.set_compact_chrome(on)`：小窗里把框里那句「把文件拖到这里…」、提示条上的闲话收掉，
  挪进悬停提示；整页上照旧摆着。
- 2026-09-28 铁律 12（用户「系统性地排查所有的提示，不管有没有用，全部都删掉」）：整页上也一句不写了，
  悬停里也不写。于是两副面孔的字一样，`set_compact_chrome` 只剩「借没借」这一层意思（`_compact`）。

锁住的是：
1. 两副面孔下都**没有提示**：提示条闲着是空的、两个文件框没有悬停说明、「确认转换」没有悬停说明
   （灰着也不说为什么——灰着就是灰着）；「转成什么格式」那行是下拉的名字，两副面孔都留着；
2. **做不成的原因仍然说**：放了文件、换了格式之后转不了，那句原因（那一下的结果）写在提示条上，
   开关小窗面孔不改它；
3. 同一个值调两次是空操作；页面级：眼睛小窗开整理那一页就进这副面孔（小窗自己的 `_note` 一个字不写），
   收起（含 Alt+F4）就恢复；
4. 没有为此多套一层 QScrollArea；界面文字守纯文字铁律；
5. 提示条上不挂假话：框空了、换回能转的格式，上一句结果 / 原因都清掉；后台有活在跑时进度那行不许被抹掉。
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


def _no_hints(page) -> None:
    """这一页此刻身上没有提示：两个文件框、确认按钮都没有悬停说明。"""
    assert page._src_box.toolTip() == "", page._src_box.toolTip()      # noqa: SLF001
    assert page._tpl_box.toolTip() == "", page._tpl_box.toolTip()      # noqa: SLF001
    assert page._confirm_btn.toolTip() == "", page._confirm_btn.toolTip()   # noqa: SLF001


# ---------------------------------------------------------------- 页面这一侧


def test_neither_face_carries_hints_and_the_caption_stays(page) -> None:
    caption = page._fmt_caption                              # noqa: SLF001
    assert caption.objectName() == "_fmt_caption"
    assert caption.text() == "转成什么格式"
    for on in (False, True, False):
        page.set_compact_chrome(on)
        assert not caption.isHidden(), "「转成什么格式」是下拉的名字，两副面孔都留着"
        assert page._hint.text() == "", "闲着的提示条是空的"      # noqa: SLF001
        _no_hints(page)


def test_a_grey_confirm_button_says_nothing_in_either_face(page) -> None:
    """灰着就是灰着（铁律 12）：框空着时按钮灰着，悬停与提示条上都不说为什么。"""
    for on in (False, True):
        page.set_compact_chrome(on)
        assert not page._confirm_btn.isEnabled()             # noqa: SLF001
        assert page._confirm_btn.toolTip() == ""             # noqa: SLF001
        assert page._hint.text() == ""                       # noqa: SLF001


def test_an_enabled_confirm_button_has_no_tooltip_either(page, tmp_path) -> None:
    page.open_path(_txt(tmp_path))
    _pick_target(page, "xlsx")
    for on in (True, False):
        page.set_compact_chrome(on)
        assert page._confirm_btn.isEnabled()                 # noqa: SLF001
        _no_hints(page)
    # 提示条上此刻是「已收进框」那句结果（放文件这一下的结果），开关小窗面孔不改它
    assert "已收进" in page._hint.text()                      # noqa: SLF001


def test_a_blocking_reason_is_said_after_the_action_in_both_faces(page, tmp_path) -> None:
    """放了文件却转不了（txt 出不了 DXF）：原因是换格式这一下的结果，照样写在提示条上。"""
    page.open_path(_txt(tmp_path))
    _pick_target(page, "dxf")
    assert not page._confirm_btn.isEnabled()                 # noqa: SLF001
    why = page._hint.text().strip()                          # noqa: SLF001
    assert why and "转不了 DXF" in why, why
    assert page._confirm_btn.toolTip() == ""                 # noqa: SLF001
    page.set_compact_chrome(True)
    assert page._hint.text().strip() == why                  # noqa: SLF001
    page.set_compact_chrome(False)
    assert page._hint.text().strip() == why                  # noqa: SLF001


def test_compact_does_not_bury_a_result_that_was_just_said(page) -> None:
    """刚说的结果（规则存好了）不能被刷新盖掉。"""
    page.set_compact_chrome(True)
    page._hint.setText("转换规则已经存好了。")                 # noqa: SLF001
    page._sync_convert_choices()                             # noqa: SLF001
    assert page._hint.text() == "转换规则已经存好了。"          # noqa: SLF001


def test_double_calls_are_idempotent(page) -> None:
    page.set_compact_chrome(True)
    page.set_compact_chrome(True)
    assert page._compact                                     # noqa: SLF001
    page.set_compact_chrome(False)
    page.set_compact_chrome(False)
    assert not page._compact                                 # noqa: SLF001
    assert not page._fmt_caption.isHidden()                  # noqa: SLF001
    assert page._hint.text() == ""                           # noqa: SLF001
    _no_hints(page)


def test_compact_adds_no_scroll_area_and_its_text_is_plain(page, tmp_path) -> None:
    from tests.test_plain_text_ui import _offenders, _visible_texts

    before = len(page.findChildren(QScrollArea))
    page.set_compact_chrome(True)
    page.open_path(_txt(tmp_path))
    _pick_target(page, "xlsx")
    assert len(page.findChildren(QScrollArea)) == before, "为这副面孔多套了一层滚动区"
    bad = _offenders(_visible_texts(page))
    assert not bad, "\n".join(bad)


def test_the_old_hint_constants_are_gone() -> None:
    """用途说明、闲话、每种转法的说明三份常量整个删掉（铁律 12），不是改成空串留着。"""
    import activity.format_activity as fa

    for name in ("_PURPOSE_TEXT", "_TARGET_TIPS"):
        assert not hasattr(fa, name), name
    assert not hasattr(fa.FormatActivity, "_IDLE_HINT")
    assert not hasattr(fa.FormatActivity, "_idle_text")


# ---------------------------------------------------------------- 眼睛小窗那一侧


def test_opening_the_format_dock_sets_compact_and_closing_restores(monkeypatch) -> None:
    win = _win(monkeypatch)
    page = win._pages["format"]                              # noqa: SLF001
    page._exec_dialogs = False                               # noqa: SLF001
    assert page._hint.text() == ""                           # noqa: SLF001

    win._dock.open_for("format", win._eye)                   # noqa: SLF001
    assert win._dock.current_key() == "format"               # noqa: SLF001
    assert page._compact                                     # noqa: SLF001
    assert not page._fmt_caption.isHidden()                  # noqa: SLF001
    # 框空着、按钮灰着：提示条上一个字都没有（灰着就是灰着）
    assert page._hint.text() == ""                           # noqa: SLF001
    _no_hints(page)
    # 小窗自己的那一行对整理页一个字不写——页面那条提示条借来了，两条不抢话
    assert win._dock._note.isHidden() and not win._dock._note.text()   # noqa: SLF001

    win._dock.close_dock()                                   # noqa: SLF001
    assert not page._compact                                 # noqa: SLF001
    assert not page._fmt_caption.isHidden()                  # noqa: SLF001
    assert page._hint.text() == ""                           # noqa: SLF001
    _no_hints(page)


def test_alt_f4_on_the_dock_also_restores_the_chrome(monkeypatch) -> None:
    win = _win(monkeypatch)
    page = win._pages["format"]                              # noqa: SLF001
    win._dock.open_for("format", win._eye)                   # noqa: SLF001
    assert page._compact                                     # noqa: SLF001
    win._dock.close()                                        # noqa: SLF001
    assert win._dock.current_key() == ""                     # noqa: SLF001
    assert not page._compact and not page._fmt_caption.isHidden()   # noqa: SLF001


def test_opening_the_dock_twice_in_a_row_keeps_the_page_restorable(monkeypatch) -> None:
    """开、收、再开、再收：每一次收都回到整页那副面孔，身上一直没有提示。"""
    win = _win(monkeypatch)
    page = win._pages["format"]                              # noqa: SLF001
    for _ in range(2):
        win._dock.open_for("format", win._eye)               # noqa: SLF001
        assert page._compact                                 # noqa: SLF001
        win._dock.close_dock()                               # noqa: SLF001
        assert not page._compact                             # noqa: SLF001
        _no_hints(page)


# ================================================================ 复核补的（2026-09-27），按铁律 12 改口径

def test_removing_the_last_file_in_compact_mode_leaves_no_stale_line(page, tmp_path) -> None:
    """小窗那副面孔下框空了：上一句「已收进框」不许还挂着（那是假话），提示条归空。"""
    p = _txt(tmp_path)
    page._src_box.add_paths([p])                             # noqa: SLF001
    page.set_compact_chrome(True)
    assert "已收进" in page._hint.text()                      # noqa: SLF001
    ok, _ = page._src_box.remove_path(p)                     # noqa: SLF001
    assert ok
    assert page._hint.text() == ""                           # noqa: SLF001


def test_switching_back_to_an_allowed_target_clears_the_stale_blocked_reason(page, tmp_path) -> None:
    """老毛病（复核抓到）：文本文件放着，目标切到转不了的 DXF 提示条说「转不了」，再切回转 Excel
    按钮亮了、那句「转不了」还挂着。现在清掉（闲着的提示条是空的）。"""
    p = _txt(tmp_path)
    page._src_box.add_paths([p])                             # noqa: SLF001
    _pick_target(page, "dxf")
    blocked = page._hint.text().strip()                      # noqa: SLF001
    assert blocked and "转不了" in blocked
    _pick_target(page, "xlsx")
    assert page._confirm_btn.isEnabled()                     # noqa: SLF001
    assert page._hint.text() == ""                           # noqa: SLF001


def test_clearing_the_box_during_a_conversion_keeps_the_progress_line(page, tmp_path, monkeypatch) -> None:
    p = _txt(tmp_path)
    page._src_box.add_paths([p])                             # noqa: SLF001
    page.set_compact_chrome(True)
    monkeypatch.setattr(page, "_workers", lambda: [object()])
    page._hint.setText("正在转换……")                          # noqa: SLF001
    page._src_box.remove_path(p)                             # noqa: SLF001
    assert page._hint.text() == "正在转换……", "转换还在跑，框空了不许把进度那行抹成空白"   # noqa: SLF001


# ================================================================ 复核补的（2026-09-28）

def test_a_file_fetched_from_the_order_keeps_the_blocked_reason(page, tmp_path, monkeypatch) -> None:
    """「从这一单的文件里选」取回来的文件转不了：原因留在提示条上，不许被「已收进」盖掉。

    同放文件那一条（上面 `test_a_blocking_reason_is_said_after_the_action_in_both_faces`）；
    原先取回那一路在 `open_path` 之后又无条件写了一遍「已收进」，按钮灰着却一个字都没说。
    """
    from bll.store import blobs

    local = _txt(tmp_path, "a.txt")
    monkeypatch.setattr(blobs, "materialize", lambda conn, row, **_k: (local, ""))
    _pick_target(page, "dxf")
    page._fetch_order_file({"id": 7, "name": "a.txt", "src_path": "a.txt"}, "any")   # noqa: SLF001
    assert page._src_box.paths() == [local]                  # noqa: SLF001
    assert not page._confirm_btn.isEnabled()                 # noqa: SLF001
    why = page._hint.text()                                  # noqa: SLF001
    assert "转不了 DXF" in why and "已收进" not in why, why


def test_a_file_fetched_from_the_order_that_cannot_be_found_says_why(page, monkeypatch) -> None:
    """取不回来：提示条上写取不回的原因（那一支还是自己写）。"""
    from bll.store import blobs

    monkeypatch.setattr(blobs, "materialize", lambda conn, row, **_k: ("", "云上没有这一份。"))
    page._fetch_order_file({"id": 7, "name": "a.txt", "src_path": "a.txt"}, "any")   # noqa: SLF001
    assert page._hint.text() == "云上没有这一份。"              # noqa: SLF001
    assert page._src_box.paths() == []                       # noqa: SLF001


def _handoff(page, tmp_path, monkeypatch, on_confirm) -> str:
    """框里先放一份，再像首页「图纸信息提取」那样交一份新的过来并直接开跑。"""
    old = tmp_path / "上一回放的合同.txt"
    old.write_text("合同号 HT-1\n", encoding="utf-8")
    page.open_path(str(old))
    new = tmp_path / "这一回的.txt"
    new.write_text("甲\n", encoding="utf-8")
    monkeypatch.setattr(page, "_convert_blocked", lambda target: "")
    monkeypatch.setattr(page, "_on_confirm", on_confirm)
    said = page.apply_params({"paths": [str(new)], "target": "xlsx", "option": "", "run": True})
    _app.processEvents()
    return said


def test_taking_files_out_of_the_box_is_said_on_the_page_with_the_result(page, tmp_path,
                                                                         monkeypatch) -> None:
    """首页跳过来之后不摆 `apply_params` 的返回值，所以「原先的 N 份已拿出去」要写在这一页上，
    跟到这一趟的结果那一句（2026-09-24 复核 #1「清掉了几份要说出来，不许悄悄换掉」）。"""
    _handoff(page, tmp_path, monkeypatch, lambda: page._hint.setText("转好了。"))   # noqa: SLF001
    assert page._hint.text() == "框里原先的 1 份文件已先拿出去。　转好了。", page._hint.text()  # noqa: SLF001


def test_taking_files_out_is_still_said_when_a_background_run_finishes(page, tmp_path,
                                                                       monkeypatch) -> None:
    """起了后台活：进度句会盖掉那句话，结果出来时要再接上；接过一次就不再跟着别的结果走。"""
    running = object()

    def start():
        page._export_worker = running                        # noqa: SLF001
        page._hint.setText("正在读文件内容……")                 # noqa: SLF001

    try:
        _handoff(page, tmp_path, monkeypatch, start)
        assert page._hint.text().startswith("框里原先的 1 份文件已先拿出去。")   # noqa: SLF001
        page._hint.setText("第 2 页……")                       # noqa: SLF001 （进度句）
        page._export_worker = None                           # noqa: SLF001
        page._on_export_done("", "这一次没转成。", "Excel")    # noqa: SLF001
        assert page._hint.text() == "框里原先的 1 份文件已先拿出去。　这一次没转成。"  # noqa: SLF001
        page._on_export_done("", "下一趟的结果。", "Excel")    # noqa: SLF001
        assert page._hint.text() == "下一趟的结果。"              # noqa: SLF001
    finally:
        page._export_worker = None                           # noqa: SLF001


def test_a_handoff_that_is_blocked_still_says_what_was_taken_out(page, tmp_path, monkeypatch) -> None:
    """交接当场被拦下（没开跑）：拿出去了几份也要写在这一页上。"""
    old = tmp_path / "上一回放的合同.txt"
    old.write_text("合同号 HT-1\n", encoding="utf-8")
    page.open_path(str(old))
    new = tmp_path / "这一回的.txt"
    new.write_text("甲\n", encoding="utf-8")
    monkeypatch.setattr(page, "_convert_blocked", lambda target: "这份转不了。")
    ran = []
    monkeypatch.setattr(page, "_on_confirm", lambda: ran.append(1))
    page.apply_params({"paths": [str(new)], "target": "xlsx", "option": "", "run": True})
    _app.processEvents()
    assert ran == []
    assert page._hint.text().startswith("框里原先的 1 份文件已先拿出去。")   # noqa: SLF001
