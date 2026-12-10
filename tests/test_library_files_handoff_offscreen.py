"""把库里的文件交给整理 / 核对 / 明言AI；首页两张卡与资源页「导出订单/合同」进整理页的缺省（2026-10-07）。

用户原话三条：
1. 「导出合同按钮会导去云文件夹选择，选完文件夹会直接进到整理界面而不是先进资源界面，也可以不选文件夹
   直接去界面里。关键是进到整理界面后必须是默认转excel里面的加工揽承合同功能，而不是不指定。同理，如果
   直接从云文件夹里点击导出合同/订单，也是默认转加工揽承合同。」
2. 「图纸信息提取也会导去云文件夹选择……进到界面以后默认是转excel的玻璃尺寸统计（立面图）功能。」
3. 「资源页里面虽然有文件列表界面，但是没法把文件直接拖出到任何界面，也需要在右键的列表里有把文件放进
   核对/整理功能的办法。」

锁：
- 整理页认首页点名交过来的那一单（`order_id` → 钉住），挑文件的窗列的是那一单；资源页的当前单一变就作废；
  资源页「导出订单/合同」交过来的不带编号，先前钉的作废；
- 只交格式不交文件：「转 Excel · 加工承揽合同」直接选上；「玻璃尺寸统计（立面图）」框还空着时也摆着、选得上，
  放进图纸之后还是它；放进来的不是图纸时它不在、确认转换不会把它当版式交给模型；
- 拖出去的是 {id, name}（`ui/widgets/library_mime`），不带 URL、不带纯文本；没有编号的行不拖；
- 核对框 / 整理页 / 明言AI 认得它；资源页自己不认（落回去不是「再导入一遍」）；
- 资源页文件右键有「放进整理」「放进核对框 1」「放进核对框 2」，交过去的是同一份 {id, name}。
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
from PySide6.QtCore import QCoreApplication, QEvent, QMimeData, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QDragEnterEvent, QDropEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QMenu  # noqa: E402

from ui.widgets.library_mime import (  # noqa: E402
    LIBRARY_MIME,
    carries_library_files,
    library_rows,
    make_library_mime,
)

_app = QApplication.instance() or QApplication([])

_MADE: list = []


@pytest.fixture(autouse=True)
def _release_pages():
    yield
    for w in _MADE:
        try:
            w.deleteLater()
        except RuntimeError:
            pass
    _MADE.clear()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def _order(no: str = "JX-9", customer: str = "冠鲁", project: str = "歇甲庄", doc: str = "") -> int:
    from bll.store import db

    conn = db.connect()
    try:
        cur = conn.execute("INSERT INTO orders(order_no, doc_no, customer, project_name)"
                           " VALUES(?, ?, ?, ?)", (no, doc, customer, project))
        conn.commit()
        return int(cur.lastrowid)
    finally:
        conn.close()


def _format_page():
    from activity.format_activity import FormatActivity

    page = FormatActivity()
    page._exec_dialogs = False                                     # noqa: SLF001
    _MADE.append(page)
    page.refresh()
    return page


def _drop(widget, mime, kind=QEvent.Type.Drop):
    """合成一次拖放事件（只到这个控件，不走真鼠标）。"""
    pos = QPointF(5, 5)
    if kind == QEvent.Type.DragEnter:
        ev = QDragEnterEvent(pos.toPoint(), Qt.DropAction.CopyAction, mime,
                             Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        widget.dragEnterEvent(ev)
    else:
        ev = QDropEvent(pos, Qt.DropAction.CopyAction, mime,
                        Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        widget.dropEvent(ev)
    return ev


# ---------------------------------------------------------------- mime

def test_the_mime_carries_ids_and_names_only() -> None:
    mime = make_library_mime([{"id": 5, "name": "合同.pdf"}, {"id": "6", "name": "料单.xls"},
                              {"id": None, "name": "没编号"}, {"id": 5, "name": "重复"}])
    assert carries_library_files(mime)
    assert library_rows(mime) == [{"id": 5, "name": "合同.pdf"}, {"id": 6, "name": "料单.xls"}]
    # 不带 URL（落回资源页不是再导入一遍），不带纯文本（落在输入框上不插一串文件名）
    assert not mime.hasUrls() and not mime.hasText()
    assert make_library_mime([{"name": "没编号"}]) is None
    assert library_rows(QMimeData()) == []


# ---------------------------------------------------------------- 整理页：点名一单 + 缺省格式

def test_the_organize_page_pins_the_order_picked_on_home(monkeypatch) -> None:
    oid = _order()
    other = _order("JX-8", "别家", "别的项目")
    page = _format_page()
    shell = {"order_id": other, "order_no": "JX-8"}
    page.context_provider = lambda: dict(shell)
    called: list[str] = []
    monkeypatch.setattr(page, "_choose_order_file", lambda which: called.append(which))
    page._exec_dialogs = True                                       # noqa: SLF001

    said = page.apply_params({"order_id": oid, "focus": "pick_order_file",
                              "target": "xlsx", "option": "contract"})
    assert page.order_context()["order_id"] == oid, "首页挑的那一单，不是资源页开着的那一单"
    assert "JX-9" in page._ctx_label.text()                         # noqa: SLF001
    assert "JX-9" in said and "加工承揽合同" in said
    assert page._current_target() == "xlsx" and page._current_option() == "contract"   # noqa: SLF001
    _app.processEvents()
    assert called == ["any"], "挑文件的窗端出来，列的是钉住的那一单"
    assert [r["id"] for r in page._order_files("any")[0]] == []    # noqa: SLF001 - 这一单名下还没文件

    # 资源页的当前单一变（进了别的文件夹），钉住的就作废
    shell["order_id"] = None
    assert page.order_context().get("order_id") is None


def test_the_resources_button_drops_an_earlier_pin(monkeypatch) -> None:
    oid = _order()
    other = _order("JX-8", "别家", "别的项目")
    page = _format_page()
    page.context_provider = lambda: {"order_id": other, "order_no": "JX-8"}
    page.apply_params({"order_id": oid, "target": "xlsx", "option": "contract"})
    assert page.order_context()["order_id"] == oid
    said = page.apply_params({"focus": "pick_order_file", "target": "xlsx", "option": "contract"})
    assert page.order_context()["order_id"] == other and "JX-8" in said


def test_an_unknown_order_is_not_pinned_and_says_so() -> None:
    page = _format_page()
    said = page.apply_params({"order_id": 999999, "target": "xlsx", "option": "contract"})
    assert "库里没有这一单" in said and page.order_context().get("order_id") is None


def test_target_only_lands_on_the_contract_with_an_empty_box() -> None:
    page = _format_page()
    page.apply_params({"target": "xlsx", "option": "contract"})
    assert page._src_box.paths() == []                               # noqa: SLF001
    assert page._current_target() == "xlsx" and page._current_option() == "contract"   # noqa: SLF001
    assert "加工承揽合同" in page._layout_combo.currentText()      # noqa: SLF001


def test_the_glass_takeoff_is_selected_before_any_drawing_and_stays_after(tmp_path) -> None:
    page = _format_page()
    page.apply_params({"target": "xlsx", "option": "glass_takeoff"})
    assert page._current_option() == "glass_takeoff"                 # noqa: SLF001
    assert page._layout_combo.currentText() == "玻璃尺寸统计（立面图）"   # noqa: SLF001

    dxf = tmp_path / "立面.dxf"
    import ezdxf

    doc = ezdxf.new()
    doc.modelspace().add_line((0, 0), (100, 0))
    doc.saveas(dxf)
    page.open_path(str(dxf))
    assert page._current_option() == "glass_takeoff", "放进图纸之后还是它"   # noqa: SLF001


def test_the_glass_takeoff_is_never_handed_to_the_model_without_a_drawing(tmp_path, monkeypatch) -> None:
    page = _format_page()
    page.apply_params({"target": "xlsx", "option": "glass_takeoff"})
    txt = tmp_path / "说明.txt"
    txt.write_text("一段字\n", encoding="utf-8")
    page.open_path(str(txt))
    # 2026-11-09 起放进不是图纸的这一条照样选着（原先悄悄换成「不指定」、点确认就交给模型），转不了的原因写在提示条上
    assert page._current_option() == "glass_takeoff", "选着的不被悄悄换掉"   # noqa: SLF001
    assert page._convert_blocked("xlsx") == "框里还没有图纸。"            # noqa: SLF001
    # 就算还停在它上面，确认转换也不把它当版式交给模型
    page._layout_combo.blockSignals(True)                              # noqa: SLF001
    seen = []
    monkeypatch.setattr(page, "_current_option", lambda: "glass_takeoff")
    monkeypatch.setattr(page, "_convert_blocked", lambda _t: "")
    monkeypatch.setattr(page, "_export_content", lambda *a, **k: seen.append(a))
    page._on_confirm()                                                 # noqa: SLF001
    assert seen == [] and page._hint.text() == "框里还没有图纸。"     # noqa: SLF001


# ---------------------------------------------------------------- 整理页 / 核对页收库里的文件

def test_the_organize_page_fetches_library_files_by_id(monkeypatch) -> None:
    page = _format_page()
    got = []
    monkeypatch.setattr(page, "_fetch_order_file", lambda row, which: got.append((row, which)) or "已收进")
    page.apply_params({"files": [{"id": 3, "name": "合同.pdf"}, {"id": 4, "name": "料单.xls"}]})
    assert got == [({"id": 3, "name": "合同.pdf"}, "any"), ({"id": 4, "name": "料单.xls"}, "any")]

    got.clear()
    _drop(page._src_box, make_library_mime([{"id": 9, "name": "图.dwg"}]))   # noqa: SLF001
    assert got == [({"id": 9, "name": "图.dwg"}, "any")], "落在框上：按编号取回"
    got.clear()
    ev = _drop(page, make_library_mime([{"id": 10, "name": "说明.docx"}]))
    assert ev.isAccepted() and got == [({"id": 10, "name": "说明.docx"}, "any")], "落在页面上同落在框上"


def test_a_plain_check_box_without_a_handler_ignores_library_drags() -> None:
    from ui.widgets.check_drop_box import CheckDropBox

    box = CheckDropBox("框")
    _MADE.append(box)
    ev = _drop(box, make_library_mime([{"id": 1, "name": "a"}]), QEvent.Type.DragEnter)
    assert not ev.isAccepted()
    box.library_handler = lambda rows: None
    ev = _drop(box, make_library_mime([{"id": 1, "name": "a"}]), QEvent.Type.DragEnter)
    assert ev.isAccepted()


def test_the_check_page_takes_files_into_the_named_box(monkeypatch) -> None:
    from activity.check_activity import CheckActivity

    page = CheckActivity()
    _MADE.append(page)
    got = []
    monkeypatch.setattr(page, "_take_order_files", lambda box, rows: got.append((box, rows)) or "收下了")
    said = page.apply_params({"files": [{"id": 3, "name": "合同.pdf"}], "box": 2})
    assert got == [(page._boxes[1], [{"id": 3, "name": "合同.pdf"}])] and "收下了" in said   # noqa: SLF001
    got.clear()
    _drop(page._boxes[0], make_library_mime([{"id": 7, "name": "料单.xls"}]))   # noqa: SLF001
    assert got == [(page._boxes[0], [{"id": 7, "name": "料单.xls"}])]         # noqa: SLF001


def test_the_chat_page_remembers_dropped_library_files_without_registering_again() -> None:
    from activity.chat_activity import ChatActivity

    page = ChatActivity()
    _MADE.append(page)
    page._session_id = 42                                             # noqa: SLF001
    page.on_library_files_dropped([{"id": 3, "name": "合同.pdf"}])
    assert page.context_files() == [{"file_id": 3, "name": "合同.pdf", "batch": True}]


# ---------------------------------------------------------------- 资源页：拖出去、右键交过去

def _orders_page():
    from activity.orders_activity import OrdersActivity

    page = OrdersActivity()
    page._exec_dialogs = False                                         # noqa: SLF001
    page._confirm_dialogs = False                                      # noqa: SLF001
    _MADE.append(page)
    return page


def test_resources_page_does_not_take_its_own_library_drags() -> None:
    page = _orders_page()
    ev = _drop(page, make_library_mime([{"id": 1, "name": "a"}]), QEvent.Type.DragEnter)
    assert not ev.isAccepted(), "落回资源页不是再导入一遍"


def _submenu(menu, name):
    # 按标题找子菜单（PySide2 上从临时 QAction 取 `a.menu()` 会失效，见 test_files_send_and_preview_offscreen._sub）
    return next(m for m in menu.findChildren(QMenu) if m.title() == name)


def test_the_file_menu_sends_files_to_organize_and_check() -> None:
    """2026-12-07 第 9 条：平铺的「放进整理 / 放进核对框」收进「发送到」子菜单，外加明言AI；「移到」另一个子菜单。"""
    page = _orders_page()
    jumps = []
    page.navigate.connect(lambda p, q: jumps.append((p, q)))
    given = []
    page.ai_files_handler = lambda rows, paths: (given.append((rows, paths)), "已把 1 份文件交给明言AI。")[1]
    rows = [{"id": 3, "name": "合同.pdf", "doc_kind": "contract"}]
    menu = QMenu()
    page._files_menu_extra(menu, rows)                                # noqa: SLF001
    top = [a.text() for a in menu.actions() if a.text()]
    assert "发送到" in top and "移到" in top
    assert not {"预览", "复制所选行", "放进整理"} & set(top)
    acts = {a.text(): a for a in _submenu(menu, "发送到").actions()}
    assert list(acts) == ["整理", "核对框 1", "核对框 2", "明言AI"]
    acts["整理"].trigger()
    acts["核对框 2"].trigger()
    assert jumps == [("format", {"files": [{"id": 3, "name": "合同.pdf"}]}),
                     ("check", {"files": [{"id": 3, "name": "合同.pdf"}], "box": 2})]
    acts["明言AI"].trigger()
    assert given == [([{"id": 3, "name": "合同.pdf"}], [])]
    assert [a.text() for a in _submenu(menu, "移到").actions()][0] == "另一个文件夹…"

    bare = QMenu()
    page._files_menu_extra(bare, [{"name": "没编号"}])                # noqa: SLF001
    assert not next(a for a in _submenu(bare, "发送到").actions() if a.text() == "整理").isEnabled()


def test_file_cards_and_rows_can_be_dragged_out() -> None:
    from bll.widgets.card_text import CardItem

    page = _orders_page()
    grid = page._file_grid                                            # noqa: SLF001
    assert grid.dragEnabled()
    item = CardItem(kind="file", key=3, title="合同.pdf", row={"id": 3, "name": "合同.pdf"})
    mime = grid._drag_provider([item])                                 # noqa: SLF001
    assert library_rows(mime) == [{"id": 3, "name": "合同.pdf"}]
    assert page._files_table.dragEnabled()                             # noqa: SLF001
    assert page._files_table.acceptDrops(), "开往外拖不许顺手关掉拖文件进来导入"   # noqa: SLF001
    # 文件夹那张网格不往外拖
    assert not page._order_grid.dragEnabled()                          # noqa: SLF001
    assert mime.formats() == [LIBRARY_MIME]
