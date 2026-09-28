"""核对框里的文件能单份拿掉、能拖出去（2026-09-27 用户拍板）。

用户原话：「起码要有鼠标放上去以后会出现红×，可以删掉，或者说往外拖到一个区域的时候就可以
删除（长按住文件进行移动的时候会唤出一片淡红区域在屏幕上下，把文件拖进去就可以丢掉）」。
在此之前文件一进框就只剩一个名字，要拿掉一份只能清空整个框。

锁住的是：
1. 框里每一份是一行控件，右边那枚叉是**画出来的**（`IconButton("close")`，按钮上没有字），
   常态藏着、鼠标放上去才露出来；
2. 点叉只拿掉那一份、`changed` 只发一次；拿掉最后一份之后框和 `clear_files` 之后一个样；
3. `set_result` 收路径、名字由框翻——云端取回的哈希名文件显示登记的原名；
4. 拖出去的 mime 带系统级文件 URL + 本应用自己那条格式；拖回本框是空操作，拖进别的框是「搬」
   （对方回 Move，本框收到 Move 才拿掉）；
5. 在一行上按住拖过起拖距离发 `drag_started`；普通点一下仍然冒泡成框的 `clicked`（点一行照旧弹菜单）。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QDropEvent, QEnterEvent, QMouseEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from ui.widgets.check_drop_box import CheckDropBox, _FileRow  # noqa: E402
from ui.widgets.discard_zones import BOX_MIME  # noqa: E402
from ui.widgets.line_icons import IconButton  # noqa: E402

_app = QApplication.instance() or QApplication([])

_ACTIONS = Qt.DropAction.MoveAction | Qt.DropAction.CopyAction


def _files(tmp_path, *names) -> list[str]:
    out = []
    for n in names:
        p = tmp_path / n
        p.write_text("编号,宽,高\nBL-1,100,200\n", encoding="utf-8-sig")
        out.append(str(p))
    return out


def _box(paths, **kw) -> CheckDropBox:
    box = CheckDropBox("核对框 1", **kw)
    if paths:
        box.add_paths(list(paths))
    return box


def _count(signal) -> list:
    got: list = []
    signal.connect(lambda *a: got.append(a))
    return got


def _drop(mime) -> QDropEvent:
    return QDropEvent(QPointF(5, 5), _ACTIONS, mime,
                      Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier)


def _mouse(kind, x: int, y: int) -> QMouseEvent:
    # 六个参数那种写法 PySide6 与 Win7 那套 PySide2 都认（七个参数的只有 Qt6 有）
    return QMouseEvent(kind, QPointF(x, y), QPointF(100 + x, 100 + y),
                       Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
                       Qt.KeyboardModifier.NoModifier)


# ---------------------------------------------------------------- 行与叉

def test_each_file_is_a_row_whose_painted_close_is_hidden_until_hover(tmp_path) -> None:
    a, b = _files(tmp_path, "料单甲.csv", "合同乙.xls")
    box = _box([a, b])

    rows = box.rows()
    assert [r.path for r in rows] == [a, b], "框里几份就几行、按放进来的顺序"
    for row in rows:
        assert isinstance(row, _FileRow) and row.objectName() == "checkDropRow"
        close = row.close_button()
        assert isinstance(close, IconButton) and close.icon_name() == "close"
        assert close.text() == "", "叉是画出来的，按钮上不许有字（铁律 5）"
        assert close.objectName() == "checkDropRowClose"
        assert row.name in close.accessibleName(), "读屏名要说清拿掉的是哪一份"
        # 铁律 12：只有图标的键，悬停就是它的名字本身（不接「：一句说明」）
        assert close.toolTip() == close.accessibleName(), close.toolTip()
        assert close.isHidden(), "常态叉要藏着"
        row.enterEvent(QEnterEvent(QPointF(1, 1), QPointF(1, 1), QPointF(1, 1)))
        assert not close.isHidden(), "鼠标放上去叉要露出来"
        row.leaveEvent(QEvent(QEvent.Type.Leave))
        assert close.isHidden(), "鼠标移开叉要藏回去"
    assert box._list.item(0).data(Qt.ItemDataRole.UserRole) == a           # noqa: SLF001
    box.deleteLater()
    _app.processEvents()


def test_clicking_the_close_removes_exactly_that_file_and_emits_changed_once(tmp_path) -> None:
    a, b = _files(tmp_path, "料单甲.csv", "合同乙.xls")
    box = _box([a, b])
    changed = _count(box.changed)

    box.row_for(a).close_button().click()
    _app.processEvents()

    assert box.paths() == [b], "只拿掉点了叉的那一份"
    assert len(changed) == 1, f"changed 要恰好发一次，发了 {len(changed)} 次"
    assert [r.path for r in box.rows()] == [b], "清单上也只剩那一份"
    assert not box._list.isHidden() and box._hint.isHidden()              # noqa: SLF001
    assert "1 份" in box._state.text()                                     # noqa: SLF001
    box.deleteLater()
    _app.processEvents()


def test_removing_the_last_file_behaves_like_clear_files(tmp_path) -> None:
    (a,) = _files(tmp_path, "料单甲.csv")
    box = _box([a])
    changed = _count(box.changed)

    ok, said = box.remove_path(a)

    assert ok and "料单甲.csv" in said and "核对框 1" in said, said
    assert box.paths() == [] and box.rows() == []
    # 2026-09-28 铁律 12：空框只有名字和虚线框——状态行空着藏着，那句引导也不回来
    assert box._state.text() == "" and box._state.isHidden()                # noqa: SLF001
    assert box._hint.isHidden() and box._hint.text() == ""                  # noqa: SLF001
    assert box._list.isHidden()                                            # noqa: SLF001
    assert len(changed) == 1
    # 再拿一次：如实说没有，不发信号
    ok2, said2 = box.remove_path(a)
    assert not ok2 and said2 == "这个框里没有这份文件。"
    assert len(changed) == 1
    box.deleteLater()
    _app.processEvents()


def test_an_empty_box_shows_only_its_name(tmp_path) -> None:
    """2026-09-28 铁律 12：空框只有名字和虚线框。

    原先那句「把料单、合同、任务单、图纸拖到这里 / 或者点一下这个框……」与状态行上的「空的」
    都删了；调用方再传 `empty_hint=` 也不摆（形参留着只为老调用方不必改）；
    `set_hint_visible` 只记开关，不再往框的悬停里塞那句话；标题的悬停不挂角色整句。
    """
    from PySide6.QtWidgets import QLabel

    box = CheckDropBox("核对框 1", empty_hint="把文件拖到这里\n或者点一下这个框")
    box.set_role("范本")
    shown = [w.text() for w in box.findChildren(QLabel) if not w.isHidden() and w.text()]
    assert shown == ["核对框 1 · 范本"], shown
    assert box._title.toolTip() == ""                                      # noqa: SLF001
    assert box.toolTip() == ""
    box.set_hint_visible(False)
    assert box.hint_visible() is False and box.toolTip() == "", box.toolTip()
    box.set_hint_visible(True)
    assert box.hint_visible() is True and box._hint.isHidden()              # noqa: SLF001
    box.deleteLater()
    _app.processEvents()


def test_remove_path_matches_the_other_spelling_of_the_same_path(tmp_path) -> None:
    """文件对话框给的是正斜杠、框里存的是反斜杠——同一份文件的两种写法都认（同 add_paths 的去重）。"""
    (a,) = _files(tmp_path, "料单甲.csv")
    box = _box([a])
    ok, _ = box.remove_path(Path(a).as_posix().upper())
    assert ok and box.paths() == []
    box.deleteLater()
    _app.processEvents()


# ---------------------------------------------------------------- 名字

def test_set_result_shows_the_registered_name_for_a_hash_named_cloud_file(tmp_path) -> None:
    """云端取回的文件本机叫 <sha256>.xlsx；`set_result` 收路径，名字由框按登记的原名翻。
    原先核对跑完那一下传的是 `BoxFile.name`（= 文件名），原名就被冲回哈希名了。"""
    cached = tmp_path / ("6e" * 32 + ".xlsx")
    cached.write_bytes(b"\xd0\xcf\x11\xe0")
    box = CheckDropBox("核对框 2")
    box.add_paths([str(cached)], names={str(cached): "26.8.13 山东冠鲁 合同.xls"})

    box.set_result("1 份文件：合同 1 份", [(str(cached), "合同：8 个价档")])

    row = box.row_for(str(cached))
    assert row is not None and row.name == "26.8.13 山东冠鲁 合同.xls"
    assert "6e6e6e" not in row._name.text()                                # noqa: SLF001
    assert row._note.text() == "合同：8 个价档" and not row._note.isHidden()  # noqa: SLF001
    assert "山东冠鲁" in row.close_button().accessibleName()
    assert box._state.text() == "1 份文件：合同 1 份"                        # noqa: SLF001
    box.deleteLater()
    _app.processEvents()


# ---------------------------------------------------------------- 拖出去

def test_the_drag_mime_carries_the_custom_type_and_the_file_url(tmp_path) -> None:
    (a,) = _files(tmp_path, "料单甲.csv")
    box = _box([a])
    mime = box.drag_mime(a)

    assert mime.hasFormat(BOX_MIME), "带子与别的框只认这一条"
    assert bytes(mime.data(BOX_MIME).data()).decode("utf-8") == a
    assert mime.hasUrls() and Path(mime.urls()[0].toLocalFile()) == Path(a), \
        "系统级的文件 URL 要在，拖到资源管理器 / 微信落的是真文件"
    assert mime.text() == "料单甲.csv"
    box.deleteLater()
    _app.processEvents()


def test_dropping_our_own_mime_back_into_the_same_box_is_a_no_op(tmp_path) -> None:
    (a,) = _files(tmp_path, "料单甲.csv")
    box = _box([a])
    changed = _count(box.changed)
    mime = box.drag_mime(a)

    event = _drop(mime)
    box.dropEvent(event)

    assert not event.isAccepted(), "拖回自己这个框：不收"
    assert box.paths() == [a] and not changed
    # 进场也不亮
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QDragEnterEvent

    enter = QDragEnterEvent(QPoint(5, 5), _ACTIONS, mime,
                            Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier)
    box.dragEnterEvent(enter)
    assert not enter.isAccepted() and box.property("dragOver") == "false"
    box.deleteLater()
    _app.processEvents()


def test_dropping_from_another_box_moves_the_file(tmp_path) -> None:
    (a,) = _files(tmp_path, "料单甲.csv")
    src = _box([a])
    dst = CheckDropBox("核对框 2")
    mime = src.drag_mime(a)

    event = _drop(mime)
    dst.dropEvent(event)

    assert event.isAccepted() and event.dropAction() == Qt.DropAction.MoveAction, \
        "从别的框拖来要回 Move（那边收到 Move 才拿掉）"
    assert dst.paths() == [a]
    # 源框拿到 drag.exec 回的 Move 才拿掉——判据只在 _after_drag 一处
    src._after_drag(a, event.dropAction())                                 # noqa: SLF001
    assert src.paths() == []
    # 回的是 Copy（资源管理器那种）就留着
    dst._after_drag(a, Qt.DropAction.CopyAction)                           # noqa: SLF001
    assert dst.paths() == [a]
    for b in (src, dst):
        b.deleteLater()
    _app.processEvents()


def test_pressing_and_moving_a_row_starts_a_drag_and_a_plain_click_still_clicks(tmp_path) -> None:
    (a,) = _files(tmp_path, "料单甲.csv")
    box = _box([a])
    row = box.row_for(a)
    started = _count(row.drag_started)
    clicked = _count(box.clicked)
    far = QApplication.startDragDistance() + 6

    # 按住、拖过起拖距离：发 drag_started；之后松手不算点了一下
    QApplication.sendEvent(row, _mouse(QEvent.Type.MouseButtonPress, 3, 3))
    QApplication.sendEvent(row, _mouse(QEvent.Type.MouseMove, 3 + 2, 3))
    assert not started, "没过起拖距离不许起拖"
    QApplication.sendEvent(row, _mouse(QEvent.Type.MouseMove, 3 + far, 3))
    assert [s[0] for s in started] == [a]
    QApplication.sendEvent(row, _mouse(QEvent.Type.MouseButtonRelease, 3 + far, 3))
    assert not clicked, "拖过之后松手不是点击"

    # 普通点一下：冒泡成框的 clicked（点一行照旧弹菜单）
    QApplication.sendEvent(row, _mouse(QEvent.Type.MouseButtonPress, 3, 3))
    QApplication.sendEvent(row, _mouse(QEvent.Type.MouseButtonRelease, 3, 3))
    assert len(clicked) == 1 and len(started) == 1
    box.deleteLater()
    _app.processEvents()


# ---------------------------------------------------------------- 核对页那条路：云端文件的原名

def test_display_name_tolerates_the_other_spelling_of_a_registered_path(tmp_path) -> None:
    """登记原名的调用方给的路径写法（正斜杠 / 大小写）与框里存的那条不一定逐字相同。"""
    cached = tmp_path / ("ab" * 32 + ".xlsx")
    cached.write_bytes(b"\xd0\xcf\x11\xe0")
    box = CheckDropBox("核对框 1")
    box.add_paths([str(cached)], names={cached.as_posix().upper(): "冠鲁 料单.xls"})
    assert box.display_name(str(cached)) == "冠鲁 料单.xls"
    assert box.rows()[0].name == "冠鲁 料单.xls"
    box.deleteLater()
    _app.processEvents()


def test_the_check_page_keeps_the_library_name_of_a_cloud_file_after_a_check(tmp_path, monkeypatch) -> None:
    """「从这一单的文件里选（含云端）」取回来的文件本机叫 <sha256>.xlsx。在此之前核对页那条路
    从没把库里的原名交给框（`_take` 只传路径），跑完核对 `_on_box_checked` 又按 `BoxFile.name`
    重摆——框里从头到尾显示的是哈希。现在原名跟着路径进框，跑完核对重摆时按路径翻回原名。"""
    import activity.check_activity as ca
    from bll.check.from_files import BoxFile
    from bll.store import blobs, db     # 页面在函数里 import 这两个，打桩要打在模块本身上

    cached = tmp_path / ("6e" * 32 + ".xlsx")
    cached.write_bytes(b"\xd0\xcf\x11\xe0")

    class _Conn:
        def close(self) -> None:
            pass

    monkeypatch.setattr(db, "connect", lambda *a, **k: _Conn())
    monkeypatch.setattr(blobs, "ensure_local", lambda conn, r, **k: (str(cached), ""))
    page = ca.CheckActivity()
    page.set_auto_box_check(False)                     # 别让它真去跑核对
    box = page._boxes[0]                               # noqa: SLF001

    page._take_order_files(box, [{"id": 105, "name": "26.8.13 山东冠鲁 合同.xls",   # noqa: SLF001
                                  "doc_kind": "contract"}])
    assert box.paths() == [str(cached)]
    assert box.rows()[0].name == "26.8.13 山东冠鲁 合同.xls", "放进框那一刻就该是原名"

    # 跑完核对那一下：页面按 BoxFile 重摆，传的是路径，名字仍是原名
    fake_box = type("B", (), {})()
    fake_box.label = box.title()
    fake_box.files = [BoxFile(path=str(cached), doc_kind="contract", read=True, note="合同：8 个价档")]
    fake_box.summary_text = lambda: "合同 1 份"
    report = type("R", (), {"checked_rules": [], "tallies": [], "findings": []})()
    page._on_box_checked([fake_box], report, "")       # noqa: SLF001
    row = box.rows()[0]
    assert row.name == "26.8.13 山东冠鲁 合同.xls", f"跑完核对退回成了 {row.name}"
    assert "6e6e6e" not in row._name.text()            # noqa: SLF001
    assert row._note.text() == "合同：8 个价档"          # noqa: SLF001
    page.deleteLater()
    _app.processEvents()
